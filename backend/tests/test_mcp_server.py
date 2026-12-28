"""Tests for the hosted stateless Streamable HTTP MCP server at /mcp and /wrapped/mcp."""

import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app.config import Settings
from app.main import create_app
from app.services.api_keys import create_api_key, revoke_api_key


async def _seed_mcp_db(app) -> None:
    now = datetime.now(timezone.utc)
    ts_old = (now - timedelta(days=75)).strftime("%Y-%m-%dT%H:%M:%SZ")
    ts_new = (now - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")

    async with app.state.db.write_lock:
        async with app.state.db.connect() as conn:
            await conn.execute(
                """
                INSERT INTO users (jellyfin_user_id, username, display_name, is_admin, timezone, allow_shared_blend)
                VALUES
                    ('u-alice', 'alice', 'Alice', 1, 'UTC', 1),
                    ('u-bob', 'bob', 'Bob', 0, 'UTC', 1),
                    ('u-carol', 'carol', 'Carol', 0, 'UTC', 0)
                """
            )
            await conn.execute(
                """
                INSERT INTO artists (id, name, normalized_name, jellyfin_artist_id, musicbrainz_id)
                VALUES (1, 'Boards of Canada', 'boards of canada', 'jf-a-boc', 'mb-a-boc')
                """
            )
            await conn.execute(
                """
                INSERT INTO artist_vibes (artist_id, moods_json, subgenres_json, energy, valence, vibe_summary, model_used, tagged_at)
                VALUES (1, '["nostalgic","atmospheric"]', '["IDM"]', 2, 3, 'Warm tape haze.', 'test', '2026-01-01T00:00:00Z')
                """
            )
            await conn.execute(
                """
                INSERT INTO tracks (id, jellyfin_item_id, jellyfin_album_id, title, normalized_title, album_name, duration_sec, release_year, genres_json, musicbrainz_id, is_orphaned)
                VALUES (1, 'jf-t-roy', 'jf-alb-mhtrtc', 'Roygbiv', 'roygbiv', 'Music Has the Right to Children', 151, 1998, '["Electronic"]', 'mb-t-roy', 0)
                """
            )
            await conn.execute(
                "INSERT INTO track_artists (track_id, artist_id, role) VALUES (1, 1, 'artist')"
            )
            await conn.execute(
                """
                INSERT INTO play_events (user_id, track_id, played_at_utc, play_duration_sec, client_name, device_name, source, source_row_id, is_qualified)
                VALUES
                    ('u-alice', 1, ?, 151, 'Finamp', 'iPhone', 'jellyfin_pr', 1, 1),
                    ('u-alice', 1, ?, 151, 'Finamp', 'iPhone', 'jellyfin_pr', 2, 1),
                    ('u-alice', 1, ?, 151, 'Finamp', 'iPhone', 'jellyfin_pr', 3, 1),
                    ('u-bob',   1, ?, 151, 'Web', 'Chrome', 'jellyfin_pr', 4, 1)
                """,
                (ts_old, ts_old, ts_old, ts_new),
            )
            await conn.commit()


def _mcp_headers(token: str | None = None) -> dict[str, str]:
    h = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }
    if token:
        h["Authorization"] = f"Bearer {token}"
    return h


async def _mcp_call(client: httpx.AsyncClient, path: str, token: str, tool: str, args: dict) -> dict:
    resp = await client.post(
        path,
        headers=_mcp_headers(token),
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": tool, "arguments": args},
        },
    )
    assert resp.status_code == 200, f"Unexpected status {resp.status_code}: {resp.text}"
    return resp.json()


@pytest.mark.asyncio
async def test_mcp_auth_tools_multiusertargeting_and_audit(test_settings: Settings) -> None:
    app = create_app(test_settings, enable_scheduler=False)
    async with app.router.lifespan_context(app):
        await _seed_mcp_db(app)

        alice_admin = {"user_id": "u-alice", "is_admin": True}
        single_key = await create_api_key(
            app.state.db, alice_admin, name="alice-stats", scopes=["stats:read"]
        )
        multi_key = await create_api_key(
            app.state.db,
            alice_admin,
            name="all-users",
            scopes=["stats:read", "blend:read", "admin"],
            allowed_user_ids=["*"],
        )

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            # Missing / bad Bearer token -> 401
            assert (
                await client.post(
                    "/mcp",
                    headers=_mcp_headers(),
                    json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                )
            ).status_code == 401
            assert (
                await client.post(
                    "/wrapped/mcp",
                    headers=_mcp_headers("jw_invalid"),
                    json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                )
            ).status_code == 401

            # tools/list works on both /mcp and /wrapped/mcp with zero redirect
            list_resp = await client.post(
                "/wrapped/mcp",
                headers=_mcp_headers(single_key["token"]),
                json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
            )
            assert list_resp.status_code == 200
            tool_names = {t["name"] for t in list_resp.json()["result"]["tools"]}
            assert "search_tracks" in tool_names
            assert "get_forgotten_favorites" in tool_names
            assert "get_blend_summary" in tool_names
            assert "list_accessible_users" in tool_names
            assert "get_sync_status" in tool_names

            # Single-user key can query own forgotten favorites with Jellyfin IDs
            ff = await _mcp_call(
                client,
                "/mcp",
                single_key["token"],
                "get_forgotten_favorites",
                {"not_played_since_days": 60, "min_plays": 3},
            )
            assert not ff["result"].get("isError", False)
            payload = json.loads(ff["result"]["content"][0]["text"])
            assert payload["tracks"][0]["title"] == "Roygbiv"
            assert payload["tracks"][0]["jellyfin_item_id"] == "jf-t-roy"
            assert payload["tracks"][0]["jellyfin_album_id"] == "jf-alb-mhtrtc"
            assert payload["tracks"][0]["jellyfin_artist_id"] == "jf-a-boc"

            # Single-user key blocked from querying bob or using admin/blend scopes
            denied_user = await _mcp_call(
                client, "/mcp", single_key["token"], "get_listening_overview", {"user": "bob"}
            )
            assert denied_user["result"]["isError"] is True

            denied_admin = await _mcp_call(
                client, "/mcp", single_key["token"], "get_sync_status", {}
            )
            assert denied_admin["result"]["isError"] is True

            denied_blend = await _mcp_call(
                client, "/mcp", single_key["token"], "get_blend_summary", {"partner": "bob"}
            )
            assert denied_blend["result"]["isError"] is True

            # Wildcard multi-user key can list users, query bob, check blend, and enforce carol opt-out
            users_call = await _mcp_call(
                client, "/wrapped/mcp", multi_key["token"], "list_accessible_users", {}
            )
            users_payload = json.loads(users_call["result"]["content"][0]["text"])
            assert users_payload["multi_user"] is True
            assert len(users_payload["users"]) == 3

            bob_ov = await _mcp_call(
                client, "/mcp", multi_key["token"], "get_listening_overview", {"user": "bob", "range": "all"}
            )
            bob_payload = json.loads(bob_ov["result"]["content"][0]["text"])
            assert bob_payload["user"] == "bob"
            assert bob_payload["total_plays"] == 1

            blend_ok = await _mcp_call(
                client, "/mcp", multi_key["token"], "get_blend_summary", {"user": "alice", "partner": "bob"}
            )
            assert not blend_ok["result"].get("isError", False)

            blend_carol = await _mcp_call(
                client, "/mcp", multi_key["token"], "get_blend_summary", {"user": "alice", "partner": "carol"}
            )
            assert blend_carol["result"]["isError"] is True

            # Admin tool works with admin scope
            sync_st = await _mcp_call(
                client, "/mcp", multi_key["token"], "get_sync_status", {}
            )
            assert not sync_st["result"].get("isError", False)
            assert json.loads(sync_st["result"]["content"][0]["text"])["user_count"] == 3

            # Revoked key immediately returns 401
            await revoke_api_key(app.state.db, alice_admin, single_key["id"])
            assert (
                await client.post(
                    "/mcp",
                    headers=_mcp_headers(single_key["token"]),
                    json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                )
            ).status_code == 401

            # Audit log captured MCP calls with metadata only
            async with app.state.db.connect() as conn:
                rows = await (
                    await conn.execute(
                        "SELECT transport, action, status_code FROM api_audit_log WHERE key_id = ? AND transport = 'mcp'",
                        (multi_key["id"],),
                    )
                ).fetchall()
                actions = {r["action"] for r in rows}
                assert "list_accessible_users" in actions
                assert "get_listening_overview" in actions
                assert "get_blend_summary" in actions
                assert "get_sync_status" in actions
