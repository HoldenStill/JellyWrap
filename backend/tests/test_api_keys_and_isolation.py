"""Tests for scoped multi-user Bearer API keys, isolation, revocation, and audit logging."""

from datetime import datetime, timedelta, timezone

import httpx
import pytest
import pytest_asyncio

from app.config import Settings
from app.main import create_app
from app.services.api_keys import (
    get_audit_logs,
    list_accessible_users,
    record_audit_log,
    resolve_target_user,
    verify_api_key,
)
from app.services.jellyfin_client import JellyfinAuthResult


class FakeAuthJF:
    def __init__(self) -> None:
        self.users = {
            "alice": JellyfinAuthResult("u-alice", "alice", "Alice", False),
            "bob": JellyfinAuthResult("u-bob", "bob", "Bob", True),
            "carol": JellyfinAuthResult("u-carol", "carol", "Carol", False),
        }

    async def authenticate_user(self, username: str, password: str) -> JellyfinAuthResult:
        return self.users[username]


@pytest_asyncio.fixture
async def keys_app(test_settings: Settings):
    app = create_app(test_settings, enable_scheduler=False)
    async with app.router.lifespan_context(app):
        app.state.jellyfin_client = FakeAuthJF()
        yield app


@pytest.mark.asyncio
async def test_api_key_lifecycle_hashing_and_privileges(keys_app) -> None:
    transport = httpx.ASGITransport(app=keys_app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as alice, httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as bob:
        await alice.post("/api/auth/login", json={"username": "alice", "password": "pw"})
        await bob.post("/api/auth/login", json={"username": "bob", "password": "pw"})
        # Provision carol
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as carol:
            await carol.post("/api/auth/login", json={"username": "carol", "password": "pw"})

        # Non-admin Alice cannot mint admin or multi-user keys
        assert (
            await alice.post("/api/keys", json={"name": "bad", "scopes": ["stats:read", "admin"]})
        ).status_code == 403
        assert (
            await alice.post("/api/keys", json={"name": "bad", "allowed_user_ids": ["*"]})
        ).status_code == 403
        assert (
            await alice.post("/api/keys", json={"name": "bad", "allowed_user_ids": ["u-bob"]})
        ).status_code == 403
        assert (await alice.get("/api/keys/users")).status_code == 403

        # Non-admin Alice creates her own read-only key
        r_a = await alice.post("/api/keys", json={"name": "Alice Agent", "scopes": ["stats:read"]})
        assert r_a.status_code == 201
        alice_key = r_a.json()
        assert alice_key["token"].startswith("jw_")
        assert alice_key["allowed_user_ids"] == ["u-alice"]

        # Plaintext token is NOT stored in SQLite
        async with keys_app.state.db.connect() as conn:
            row = await (
                await conn.execute("SELECT key_hash, key_prefix FROM api_keys WHERE id = ?", (alice_key["id"],))
            ).fetchone()
            assert alice_key["token"] not in row["key_hash"]
            assert row["key_prefix"] == alice_key["token"][:11]

        # Key listing never leaks plaintext token
        listed = await alice.get("/api/keys")
        assert listed.status_code == 200
        assert "token" not in listed.json()["keys"][0]

        # API key cannot mint another API key (cookie-only)
        mint_via_bearer = await alice.post(
            "/api/keys",
            headers={"Authorization": f"Bearer {alice_key['token']}"},
            json={"name": "nested"},
        )
        # Alice client still has cookie, so use a fresh client with ONLY Bearer header
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as bearer_only:
            resp = await bearer_only.post(
                "/api/keys",
                headers={"Authorization": f"Bearer {alice_key['token']}"},
                json={"name": "nested"},
            )
            assert resp.status_code == 401
        assert mint_via_bearer.status_code == 201  # Cookie request succeeded

        # Verify single-user key cannot resolve another user
        ctx_a = await verify_api_key(keys_app.state.db, alice_key["token"])
        assert ctx_a is not None
        assert [u["user_id"] for u in await list_accessible_users(keys_app.state.db, ctx_a)] == ["u-alice"]
        with pytest.raises(Exception) as exc:
            await resolve_target_user(keys_app.state.db, ctx_a, "u-bob")
        assert exc.value.status_code == 403

        # Revoked key is rejected
        rev = await alice.delete(f"/api/keys/{alice_key['id']}")
        assert rev.status_code == 200
        assert rev.json()["revoked_at"] is not None
        assert await verify_api_key(keys_app.state.db, alice_key["token"]) is None

        # Admin Bob can list users and create a multi-user + wildcard key
        users_resp = await bob.get("/api/keys/users")
        assert users_resp.status_code == 200
        assert len(users_resp.json()["users"]) == 3

        r_multi = await bob.post(
            "/api/keys",
            json={"name": "Household", "scopes": ["stats:read", "blend:read"], "allowed_user_ids": ["u-alice", "u-bob"]},
        )
        assert r_multi.status_code == 201
        ctx_multi = await verify_api_key(keys_app.state.db, r_multi.json()["token"])
        assert (await resolve_target_user(keys_app.state.db, ctx_multi, "alice"))["user_id"] == "u-alice"
        with pytest.raises(Exception) as exc_c:
            await resolve_target_user(keys_app.state.db, ctx_multi, "carol")
        assert exc_c.value.status_code == 403

        r_wild = await bob.post(
            "/api/keys",
            json={"name": "All Users", "scopes": ["stats:read", "admin"], "allowed_user_ids": ["*"]},
        )
        assert r_wild.status_code == 201
        ctx_wild = await verify_api_key(keys_app.state.db, r_wild.json()["token"])
        assert len(await list_accessible_users(keys_app.state.db, ctx_wild)) == 3
        assert (await resolve_target_user(keys_app.state.db, ctx_wild, "carol"))["user_id"] == "u-carol"
        assert ctx_wild.has_scope("admin") is True

        # Non-admin Alice cannot view Bob's key logs
        assert (await alice.get(f"/api/keys/{r_wild.json()['id']}/logs")).status_code == 403


@pytest.mark.asyncio
async def test_api_key_expiration_and_audit_retention(keys_app) -> None:
    keys_app.state.settings.audit_log_max_per_key = 3
    transport = httpx.ASGITransport(app=keys_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as bob:
        await bob.post("/api/auth/login", json={"username": "bob", "password": "pw"})

        # Past expiration rejected
        past = (datetime.now(timezone.utc) - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
        assert (
            await bob.post("/api/keys", json={"name": "old", "expires_at": past})
        ).status_code == 400

        # Valid future key
        future = (datetime.now(timezone.utc) + timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ")
        created = (
            await bob.post("/api/keys", json={"name": "audit-test", "expires_at": future})
        ).json()
        key_id = created["id"]

        for i in range(5):
            await record_audit_log(
                keys_app.state.db,
                key_id=key_id,
                target_user_id="u-bob",
                transport="mcp",
                action=f"tool_{i}",
                status_code=200,
                duration_ms=10 + i,
                settings=keys_app.state.settings,
            )

        logs_resp = await bob.get(f"/api/keys/{key_id}/logs")
        assert logs_resp.status_code == 200
        logs = logs_resp.json()["logs"]
        # Retention cap of 3 enforced, newest first
        assert [l["action"] for l in logs] == ["tool_4", "tool_3", "tool_2"]
        assert logs[0]["transport"] == "mcp"
        # No argument payload column leaked
        assert "args" not in logs[0]

        # Force expire in DB and ensure verify_api_key rejects it
        async with keys_app.state.db.write_lock:
            async with keys_app.state.db.connect() as conn:
                await conn.execute(
                    "UPDATE api_keys SET expires_at = ? WHERE id = ?", (past, key_id)
                )
                await conn.commit()
        assert await verify_api_key(keys_app.state.db, created["token"]) is None


@pytest.mark.asyncio
async def test_migration_003_safe_album_id_backfill(test_settings: Settings) -> None:
    from app.db import create_database

    db = create_database(test_settings)
    await db.init()
    async with db.write_lock:
        async with db.connect() as conn:
            cols_artists = [
                r["name"] for r in await (await conn.execute("PRAGMA table_info(artists)")).fetchall()
            ]
            cols_tracks = [
                r["name"] for r in await (await conn.execute("PRAGMA table_info(tracks)")).fetchall()
            ]
            assert "jellyfin_artist_id" in cols_artists
            assert "jellyfin_album_id" in cols_tracks
