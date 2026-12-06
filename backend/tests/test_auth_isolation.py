"""Tests for Jellyfin-delegated authentication, cookie signing, and strict isolation."""

from collections.abc import AsyncIterator

import httpx
import pytest
import pytest_asyncio

from app.auth import SESSION_COOKIE_NAME
from app.config import Settings
from app.main import create_app
from app.services.jellyfin_client import JellyfinAuthError, JellyfinAuthResult


class FakeJellyfinClient:
    """In-memory mock of JellyfinClient for auth tests."""

    def __init__(self) -> None:
        self.users = {
            ("alice", "alice-pw"): JellyfinAuthResult(
                user_id="jf-alice",
                username="alice",
                display_name="alice",
                is_admin=False,
            ),
            ("bob", "bob-pw"): JellyfinAuthResult(
                user_id="jf-bob",
                username="bob",
                display_name="bob",
                is_admin=True,
            ),
        }

    async def authenticate_user(
        self, username: str, password: str
    ) -> JellyfinAuthResult:
        res = self.users.get((username, password))
        if res is None:
            raise JellyfinAuthError("Invalid Jellyfin username or password")
        return res


@pytest_asyncio.fixture
async def auth_app(test_settings: Settings):
    app = create_app(test_settings)
    async with app.router.lifespan_context(app):
        app.state.jellyfin_client = FakeJellyfinClient()
        yield app


@pytest.mark.asyncio
async def test_login_logout_and_cookie_security(auth_app) -> None:
    transport = httpx.ASGITransport(app=auth_app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as client:
        # Unauthenticated /me fails
        resp = await client.get("/api/auth/me")
        assert resp.status_code == 401

        # Invalid password fails
        bad = await client.post(
            "/api/auth/login", json={"username": "alice", "password": "wrong"}
        )
        assert bad.status_code == 401

        # Valid login provisions user & sets HttpOnly cookie
        ok = await client.post(
            "/api/auth/login", json={"username": "alice", "password": "alice-pw"}
        )
        assert ok.status_code == 200
        assert ok.json()["user_id"] == "jf-alice"
        assert ok.json()["is_admin"] is False
        assert SESSION_COOKIE_NAME in ok.cookies

        me = await client.get("/api/auth/me")
        assert me.status_code == 200
        assert me.json()["username"] == "alice"

        # Tampered cookie is rejected
        tampered = httpx.AsyncClient(
            transport=transport,
            base_url="http://testserver",
            cookies={SESSION_COOKIE_NAME: "tampered.cookie.value"},
        )
        async with tampered:
            bad_me = await tampered.get("/api/auth/me")
            assert bad_me.status_code == 401

        # Logout clears session
        out = await client.post("/api/auth/logout")
        assert out.status_code == 200
        after_out = await client.get("/api/auth/me")
        assert after_out.status_code == 401


@pytest.mark.asyncio
async def test_admin_gating_and_cross_user_isolation(auth_app) -> None:
    transport = httpx.ASGITransport(app=auth_app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as alice_client, httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as bob_client:
        await alice_client.post(
            "/api/auth/login", json={"username": "alice", "password": "alice-pw"}
        )
        await bob_client.post(
            "/api/auth/login", json={"username": "bob", "password": "bob-pw"}
        )

        # Non-admin Alice is blocked from /api/admin/status
        alice_admin = await alice_client.get("/api/admin/status")
        assert alice_admin.status_code == 403

        # Admin Bob can access /api/admin/status
        bob_admin = await bob_client.get("/api/admin/status")
        assert bob_admin.status_code == 200
        assert bob_admin.json()["user_count"] == 2

        # Alice updates her preferences; Bob's remain unaffected
        patch_a = await alice_client.patch(
            "/api/users/me/preferences",
            json={"timezone": "Europe/London", "min_play_sec": 45, "allow_shared_blend": True},
        )
        assert patch_a.status_code == 200
        assert patch_a.json()["timezone"] == "Europe/London"

        bob_prefs = await bob_client.get("/api/users/me/preferences")
        assert bob_prefs.status_code == 200
        assert bob_prefs.json()["timezone"] == "America/Chicago"
        assert bob_prefs.json()["min_play_sec"] == 30
        assert bob_prefs.json()["allow_shared_blend"] is False

        # Mutual blend opt-in check: Alice opted in, Bob has not -> Bob absent from partners
        alice_partners = await alice_client.get("/api/users/blend-partners")
        assert alice_partners.status_code == 200
        assert alice_partners.json()["partners"] == []

        # Bob cannot view blend partners while opted out
        bob_partners_denied = await bob_client.get("/api/users/blend-partners")
        assert bob_partners_denied.status_code == 403

        # Once Bob opts in, they see each other
        await bob_client.patch(
            "/api/users/me/preferences", json={"allow_shared_blend": True}
        )
        alice_partners_ok = await alice_client.get("/api/users/blend-partners")
        assert [p["user_id"] for p in alice_partners_ok.json()["partners"]] == ["jf-bob"]
