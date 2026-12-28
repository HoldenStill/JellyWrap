"""Tests for deterministic SQL analytics, Partner Blend, Wrapped snapshots, and OpenRouter vibes."""

import json

import httpx
import pytest

from app.config import Settings
from app.main import create_app
from app.services.jellyfin_client import JellyfinAuthResult
from app.services.openrouter import tag_untagged_artists


class FakeAuthJF:
    def __init__(self, users: dict[str, JellyfinAuthResult]) -> None:
        self.users = users

    async def authenticate_user(self, username: str, password: str) -> JellyfinAuthResult:
        return self.users[username]

    async def open_audio_stream(self, item_id: str, range_header: str | None = None):
        def handler(request: httpx.Request) -> httpx.Response:
            if request.headers.get("Range") == "bytes=0-3":
                return httpx.Response(
                    206,
                    content=b"ID3\x04",
                    headers={
                        "Content-Type": "audio/mpeg",
                        "Content-Range": "bytes 0-3/10",
                        "Accept-Ranges": "bytes",
                    },
                )
            return httpx.Response(
                200,
                content=b"ID3\x04\x00\x00\x00\x00\x00\x00",
                headers={"Content-Type": "audio/mpeg", "Accept-Ranges": "bytes"},
            )

        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        req = client.build_request(
            "GET",
            f"http://jellyfin.test/Audio/{item_id}/stream",
            headers={"Range": range_header} if range_header else {},
        )
        resp = await client.send(req, stream=True)
        return client, resp

    async def fetch_track_lyrics(self, item_id: str) -> list[str] | None:
        if item_id == "jf-1":
            return [
                "Instrumental intro",
                "Around the world, around the world",
                "Around the world, around the world",
                "Around the world, around the world",
            ]
        return None


async def _seed_sample_plays(app) -> None:
    async with app.state.db.write_lock:
        async with app.state.db.connect() as conn:
            await conn.execute(
                """
                INSERT INTO users (jellyfin_user_id, username, display_name, is_admin, timezone, allow_shared_blend)
                VALUES
                    ('u-alice', 'alice', 'Alice', 1, 'America/Chicago', 1),
                    ('u-bob', 'bob', 'Bob', 0, 'America/Chicago', 1),
                    ('u-carol', 'carol', 'Carol', 0, 'UTC', 0)
                """
            )
            await conn.execute(
                "INSERT INTO artists (id, name, normalized_name) VALUES (1, 'Daft Punk', 'daft punk'), (2, 'Burial', 'burial')"
            )
            await conn.execute(
                """
                INSERT INTO tracks (id, jellyfin_item_id, title, normalized_title, album_name, duration_sec, release_year, genres_json, art_cache_key)
                VALUES
                    (1, 'jf-1', 'Veridis Quo', 'veridis quo', 'Discovery', 345, 2001, '["Electronic"]', 'item_album_discovery'),
                    (2, 'jf-2', 'Archangel', 'archangel', 'Untrue', 238, 2007, '["Dubstep"]', 'item_album_untrue')
                """
            )
            await conn.execute(
                "INSERT INTO track_artists (track_id, artist_id, role) VALUES (1, 1, 'artist'), (2, 2, 'artist')"
            )
            # Alice plays: 2025-01-10, 2025-01-11, 2025-01-12 (3-day streak)
            await conn.execute(
                """
                INSERT INTO play_events (user_id, track_id, played_at_utc, play_duration_sec, client_name, device_name, source, source_row_id, is_qualified)
                VALUES
                    ('u-alice', 1, '2025-01-11T04:00:00Z', 300, 'Web', 'Firefox', 'jellyfin_pr', 1, 1),
                    ('u-alice', 1, '2025-01-12T04:00:00Z', 300, 'Web', 'Firefox', 'jellyfin_pr', 2, 1),
                    ('u-alice', 2, '2025-01-13T04:00:00Z', 240, 'Finamp', 'iPhone', 'jellyfin_pr', 3, 1),
                    ('u-bob',   1, '2025-01-15T12:00:00Z', 300, 'Web', 'Chrome', 'jellyfin_pr', 4, 1)
                """
            )
            await conn.commit()


@pytest.mark.asyncio
async def test_analytics_overview_heatmap_and_wrapped(test_settings: Settings) -> None:
    app = create_app(test_settings, enable_scheduler=False)
    async with app.router.lifespan_context(app):
        await _seed_sample_plays(app)
        app.state.jellyfin_client = FakeAuthJF(
            {
                "alice": JellyfinAuthResult("u-alice", "alice", "Alice", True),
                "bob": JellyfinAuthResult("u-bob", "bob", "Bob", False),
                "carol": JellyfinAuthResult("u-carol", "carol", "Carol", False),
            }
        )

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            await client.post("/api/auth/login", json={"username": "alice", "password": "pw"})

            ov = await client.get("/api/analytics/overview?range=all")
            assert ov.status_code == 200
            data = ov.json()
            assert data["total_plays"] == 3
            assert data["total_minutes"] == 14.0
            assert data["active_days"] == 3
            assert data["longest_streak"] == 3
            assert data["unique_artists"] == 2

            # 2025-01-11T04:00:00Z in America/Chicago (UTC-6) is 2025-01-10 22:00 (Friday=4, hour=22)
            hm = await client.get("/api/analytics/heatmap?range=all")
            assert hm.status_code == 200
            assert hm.json()["matrix"][4][22] == 1

            # Generate & fetch Wrapped snapshot
            wr = await client.post("/api/wrapped/generate", json={"period_key": "2025"})
            assert wr.status_code == 200
            wr_data = wr.json()
            assert wr_data["top_artists"][0]["name"] == "Daft Punk"
            assert wr_data["top_artists"][0]["art_cache_key"] == "item_album_discovery"
            assert wr_data["persona"] == "The Night Owl"
            assert wr_data["biggest_day"] == {"date": "2025-01-10", "minutes": 5.0, "plays": 1}
            assert wr_data["longest_binge"] is not None
            assert wr_data["top_artist_share_pct"] == 71.4
            assert wr_data["monthly_timeline"][0]["month"] == "2025-01"
            assert wr_data["monthly_timeline"][0]["top_artist"] == "Daft Punk"
            assert wr_data["personalized_copy"]["headline"]
            assert wr_data["top_track_lyric"] == {
                "track_title": "Veridis Quo",
                "artist_name": "Daft Punk",
                "lines": [
                    "Instrumental intro",
                    "Around the world, around the world",
                    "Around the world, around the world",
                    "Around the world, around the world",
                ],
            }

            wr_get = await client.get("/api/wrapped/2025")
            assert wr_get.status_code == 200
            assert wr_get.json()["period_key"] == "2025"

            # Binges endpoint
            bg = await client.get("/api/analytics/binges?range=all")
            assert bg.status_code == 200
            assert len(bg.json()["binges"]) >= 1

            # Audio preview proxy with Range support
            aud = await client.get("/api/audio/1/preview", headers={"Range": "bytes=0-3"})
            assert aud.status_code == 206
            assert aud.content == b"ID3\x04"
            assert aud.headers["content-range"] == "bytes 0-3/10"

            aud_missing = await client.get("/api/audio/999/preview")
            assert aud_missing.status_code == 404


@pytest.mark.asyncio
async def test_partner_blend_mutual_opt_in_and_comparison(test_settings: Settings) -> None:
    app = create_app(test_settings, enable_scheduler=False)
    async with app.router.lifespan_context(app):
        await _seed_sample_plays(app)
        app.state.jellyfin_client = FakeAuthJF(
            {
                "alice": JellyfinAuthResult("u-alice", "alice", "Alice", True),
                "carol": JellyfinAuthResult("u-carol", "carol", "Carol", False),
            }
        )
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            await client.post("/api/auth/login", json={"username": "alice", "password": "pw"})

            # Carol opted out -> 403
            denied = await client.get("/api/blend/u-carol")
            assert denied.status_code == 403

            # Bob opted in -> allowed, Daft Punk shared, Alice played it first
            ok = await client.get("/api/blend/u-bob")
            assert ok.status_code == 200
            blend = ok.json()
            assert blend["shared_artists"][0]["name"] == "Daft Punk"
            assert blend["shared_artists"][0]["first_listener"] == "you"
            assert 10 <= blend["compatibility_score"] <= 99


@pytest.mark.asyncio
async def test_openrouter_vibe_tagging_mocked_and_fallback(test_settings: Settings) -> None:
    app = create_app(test_settings, enable_scheduler=False)
    async with app.router.lifespan_context(app):
        await _seed_sample_plays(app)

        # Graceful degradation when OPENROUTER_API_KEY is unset
        skipped = await tag_untagged_artists(app.state.db, test_settings)
        assert skipped["status"] == "skipped"
        assert skipped["tagged"] == 0

        # Pre-seed MusicBrainz + Last.fm grounding cache for artist 1 (Daft Punk); leave artist 2 empty
        async with app.state.db.write_lock:
            async with app.state.db.connect() as conn:
                await conn.execute(
                    """
                    INSERT INTO artist_tag_sources (
                        artist_id, musicbrainz_genres_json, musicbrainz_tags_json,
                        lastfm_tags_json, fetched_at
                    )
                    VALUES (
                        1,
                        '[{"name":"french house","count":15}]',
                        '[]',
                        '[{"name":"electronic","count":100},{"name":"dance","count":80}]',
                        strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
                    )
                    """
                )
                await conn.commit()

        # Disable live external grounding during this mocked OpenRouter test
        test_settings.openrouter_api_key = "or-test-key"
        test_settings.musicbrainz_enabled = False
        test_settings.lastfm_api_key = ""
        test_settings.openrouter_web_fallback = True
        test_settings.openrouter_web_max_per_run = 1

        requests_seen: list[dict] = []

        def handler(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content)
            requests_seen.append(body)
            assert body["response_format"]["json_schema"]["strict"] is True
            assert body["provider"]["require_parameters"] is True
            assert any(p.get("id") == "response-healing" for p in body["plugins"])

            if body.get("tools") == [{"type": "openrouter:web_search"}]:
                # Web-search fallback call for Burial (artist 2)
                return httpx.Response(
                    200,
                    json={
                        "choices": [
                            {
                                "message": {
                                    "content": json.dumps(
                                        {
                                            "artists": [
                                                {
                                                    "artist_id": 2,
                                                    "primary_genres": ["Dubstep", "Electronic"],
                                                    "subgenres": ["Future Garage"],
                                                    "moods": ["nocturnal", "melancholic", "dreamy"],
                                                    "energy": 2,
                                                    "valence": 2,
                                                    "confidence": 0.9,
                                                    "vibe_summary": "Rain-soaked late-night bass.",
                                                }
                                            ]
                                        }
                                    )
                                }
                            }
                        ]
                    },
                )

            # First-pass batch includes grounded MB/Last.fm tags for artist 1 and top_tracks
            user_msg = body["messages"][1]["content"]
            assert "french house" in user_msg
            assert "Veridis Quo" in user_msg
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "content": json.dumps(
                                    {
                                        "artists": [
                                            {
                                                "artist_id": 1,
                                                "primary_genres": ["Electronic", "House"],
                                                "subgenres": ["French House", "House"],  # House deduped
                                                "moods": ["groovy", "nostalgic"],
                                                "energy": 4,
                                                "valence": 4,
                                                "confidence": 0.92,
                                                "vibe_summary": "Robotic disco euphoria.",
                                            },
                                            {
                                                "artist_id": 2,
                                                "primary_genres": ["Electronic"],
                                                "subgenres": ["Dubstep"],
                                                "moods": ["nocturnal", "melancholic"],
                                                "energy": 3,
                                                "valence": 2,
                                                "confidence": 0.45,
                                                "vibe_summary": "Rough guess.",
                                            },
                                        ]
                                    }
                                )
                            }
                        }
                    ]
                },
            )

        mock_http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        async with mock_http:
            res = await tag_untagged_artists(
                app.state.db, test_settings, http_client=mock_http
            )
        assert res["status"] == "ok"
        assert res["tagged"] == 2
        assert res["web_fallbacks"] == 1
        assert len(requests_seen) == 2

        async with app.state.db.connect() as conn:
            a1 = await (
                await conn.execute(
                    "SELECT primary_genres_json, subgenres_json, grounding_source, confidence, prompt_version FROM artist_vibes WHERE artist_id = 1"
                )
            ).fetchone()
            assert json.loads(a1["primary_genres_json"]) == ["Electronic", "House"]
            assert json.loads(a1["subgenres_json"]) == ["French House"]  # Duplicate removed
            assert a1["grounding_source"] == "mb+lfm+llm"
            assert a1["prompt_version"] == 2
            assert a1["confidence"] == 0.92

            a2 = await (
                await conn.execute(
                    "SELECT moods_json, energy, grounding_source, confidence FROM artist_vibes WHERE artist_id = 2"
                )
            ).fetchone()
            assert json.loads(a2["moods_json"]) == ["nocturnal", "melancholic", "dreamy"]
            assert a2["energy"] == 2
            assert a2["grounding_source"] == "web+llm"
            assert a2["confidence"] == 0.9

            # Verify manually_locked skips upgrade_legacy
            await conn.execute(
                "UPDATE artist_vibes SET prompt_version = 1, grounding_source = 'legacy', manually_locked = 1 WHERE artist_id = 1"
            )
            await conn.commit()

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as mock_http2:
            up_res = await tag_untagged_artists(
                app.state.db, test_settings, mode="upgrade_legacy", http_client=mock_http2
            )
        assert up_res["tagged"] == 0

        # Verify Admin inspect + manual override + status endpoints
        app.state.jellyfin_client = FakeAuthJF(
            {"alice": JellyfinAuthResult("u-alice", "alice", "Alice", True)}
        )
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            await client.post("/api/auth/login", json={"username": "alice", "password": "pw"})

            st = await client.get("/api/admin/status")
            assert st.status_code == 200
            assert st.json()["musicbrainz_enabled"] is False
            assert st.json()["lastfm_configured"] is False

            insp = await client.get("/api/admin/vibes/inspect/1")
            assert insp.status_code == 200
            assert insp.json()["sources"]["musicbrainz_genres"][0]["name"] == "french house"

            ov = await client.put(
                "/api/admin/vibes/2",
                json={
                    "primary_genres": ["Dubstep"],
                    "subgenres": ["Future Garage"],
                    "moods": ["nocturnal", "hypnotic"],
                    "energy": 2,
                    "valence": 2,
                    "vibe_summary": "Manual override.",
                    "manually_locked": True,
                },
            )
            assert ov.status_code == 200
            assert ov.json()["grounding_source"] == "manual"
            assert ov.json()["manually_locked"] is True
