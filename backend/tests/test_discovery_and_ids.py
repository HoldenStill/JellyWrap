"""Tests for behavioral discovery signals, Jellyfin ID exposure/resolution, and Bearer REST auth."""

import json
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
import pytest

from app.config import Settings
from app.main import create_app
from app.services.api_keys import create_api_key
from app.services.jellyfin_client import JellyfinAuthResult


class MockDiscoveryJF:
    def __init__(self) -> None:
        self.lyric_calls: list[str] = []

    async def authenticate_user(self, username: str, password: str) -> JellyfinAuthResult:
        return JellyfinAuthResult("u-alice", "alice", "Alice", True)

    async def fetch_track_lyrics(self, item_id: str) -> list[str] | None:
        self.lyric_calls.append(item_id)
        if item_id == "jf-t1":
            return ["Line one", "Line two", "Line three"]
        return None

    async def get_artist_by_name(self, name: str) -> dict[str, Any] | None:
        if name == "Orphan Band":
            return {
                "Id": "jf-artist-orphan",
                "ImageTags": {"Primary": "p1"},
                "ProviderIds": {"MusicBrainzArtist": "mb-a-orphan"},
            }
        return None

    async def get_album_by_name(self, album_name: str, artist_name: str | None = None) -> dict[str, Any] | None:
        if album_name == "Untrue":
            return {"Id": "jf-album-untrue-resolved"}
        return None

    async def search_audio_items(self, query: str, limit: int = 10) -> list[dict[str, Any]]:
        if "ghost song" in query.lower():
            return [
                {
                    "Id": "jf-resolved-ghost",
                    "Name": "Ghost Song",
                    "AlbumId": "jf-album-ghost",
                    "Artists": ["Orphan Band"],
                    "RunTimeTicks": 200_000_0000,
                    "ProductionYear": 2020,
                    "ProviderIds": {"MusicBrainzTrack": "mb-t-ghost"},
                }
            ]
        return []


async def _seed_discovery_db(app) -> None:
    now = datetime.now(timezone.utc)
    old_90d = (now - timedelta(days=90)).strftime("%Y-%m-%dT%H:%M:%SZ")
    old_89d = (now - timedelta(days=89)).strftime("%Y-%m-%dT%H:%M:%SZ")
    recent_1d = (now - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%SZ")

    async with app.state.db.write_lock:
        async with app.state.db.connect() as conn:
            await conn.execute(
                """
                INSERT INTO users (jellyfin_user_id, username, display_name, is_admin, timezone, allow_shared_blend)
                VALUES
                    ('u-alice', 'alice', 'Alice', 1, 'UTC', 1),
                    ('u-bob', 'bob', 'Bob', 0, 'UTC', 1)
                """
            )
            await conn.execute(
                """
                INSERT INTO artists (id, name, normalized_name, jellyfin_artist_id, musicbrainz_id)
                VALUES
                    (1, 'Burial', 'burial', 'jf-a-burial', 'mb-a-1'),
                    (2, 'Daft Punk', 'daft punk', 'jf-a-dp', 'mb-a-2'),
                    (3, 'Orphan Band', 'orphan band', NULL, NULL)
                """
            )
            await conn.execute(
                """
                INSERT INTO artist_vibes (artist_id, primary_genres_json, moods_json, subgenres_json, energy, valence, confidence, grounding_source, prompt_version, vibe_summary, model_used, tagged_at)
                VALUES
                    (1, '["Future Garage","Electronic"]', '["nocturnal","melancholic"]', '["UK Bass"]', 2, 2, 0.91, 'mb+lfm+llm', 2, 'Dark rain.', 'test', '2026-01-01T00:00:00Z'),
                    (2, '["French House"]', '["groovy","energetic"]', '["Filter House"]', 4, 5, 0.95, 'mb+lfm+llm', 2, 'Fun synth.', 'test', '2026-01-01T00:00:00Z')
                """
            )
            await conn.execute(
                """
                INSERT INTO tracks (id, jellyfin_item_id, jellyfin_album_id, title, normalized_title, album_name, duration_sec, release_year, genres_json, musicbrainz_id, is_orphaned)
                VALUES
                    (1, 'jf-t1', 'jf-alb-1', 'Archangel', 'archangel', 'Untrue', 240, 2007, '["Electronic"]', 'mb-t-1', 0),
                    (2, 'jf-t2', 'jf-alb-2', 'One More Time', 'one more time', 'Discovery', 320, 2001, '["House"]', 'mb-t-2', 0),
                    (3, NULL, NULL, 'Ghost Song', 'ghost song', 'Lost', NULL, NULL, '[]', NULL, 1)
                """
            )
            await conn.execute(
                """
                INSERT INTO track_artists (track_id, artist_id, role)
                VALUES (1, 1, 'artist'), (2, 2, 'artist'), (3, 3, 'artist')
                """
            )
            # Track 1: 3 qualified plays 90d ago (240s, 240s, 180s) -> forgotten favorite!
            # Track 2: 1 qualified play (1d ago) + 1 skip (10s) -> 50% skip rate
            # Track 3: 1 orphaned play (90d ago)
            await conn.execute(
                """
                INSERT INTO play_events (user_id, track_id, played_at_utc, play_duration_sec, client_name, device_name, source, source_row_id, is_qualified)
                VALUES
                    ('u-alice', 1, ?, 240, 'Finamp', 'iPhone', 'jellyfin_pr', 1, 1),
                    ('u-alice', 1, ?, 240, 'Finamp', 'iPhone', 'jellyfin_pr', 2, 1),
                    ('u-alice', 1, ?, 180, 'Web', 'Chrome', 'jellyfin_pr', 3, 1),
                    ('u-alice', 2, ?, 300, 'Web', 'Chrome', 'jellyfin_pr', 4, 1),
                    ('u-alice', 2, ?, 10,  'Web', 'Chrome', 'jellyfin_pr', 5, 0),
                    ('u-alice', 3, ?, 150, 'Finamp', 'iPhone', 'jellyfin_pr', 6, 1)
                """,
                (old_90d, old_90d, old_89d, recent_1d, recent_1d, old_90d),
            )
            await conn.commit()


@pytest.mark.asyncio
async def test_discovery_filters_behavior_ids_and_bearer_auth(test_settings: Settings) -> None:
    app = create_app(test_settings, enable_scheduler=False)
    async with app.router.lifespan_context(app):
        await _seed_discovery_db(app)
        mock_jf = MockDiscoveryJF()
        app.state.jellyfin_client = mock_jf

        # Create stats-only key for Alice (no admin, no blend)
        alice_user = {"user_id": "u-alice", "is_admin": True}
        stats_key = await create_api_key(
            app.state.db, alice_user, name="stats-only", scopes=["stats:read"]
        )
        headers = {"Authorization": f"Bearer {stats_key['token']}"}

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            # Blend & Admin rejected when key lacks those scopes
            assert (await client.get("/api/blend/partners", headers=headers)).status_code == 403
            assert (await client.get("/api/admin/status", headers=headers)).status_code == 403

            # Top tracks expose Jellyfin & MusicBrainz IDs
            top = await client.get("/api/analytics/top?kind=tracks&range=all", headers=headers)
            assert top.status_code == 200
            t0 = top.json()["items"][0]
            assert t0["jellyfin_item_id"] == "jf-t1"
            assert t0["jellyfin_album_id"] == "jf-alb-1"
            assert t0["jellyfin_artist_id"] == "jf-a-burial"
            assert t0["musicbrainz_id"] == "mb-t-1"

            # Album detail endpoint works
            alb = await client.get("/api/analytics/album?album_name=Untrue", headers=headers)
            assert alb.status_code == 200
            assert alb.json()["jellyfin_album_id"] == "jf-alb-1"
            assert alb.json()["tracks"][0]["jellyfin_item_id"] == "jf-t1"

            # Composable track search: moods + max_skip_rate + not_played_since_days
            res = await client.get(
                "/api/discovery/tracks?moods=nocturnal&moods=melancholic&match_mode=all&energy_max=3&max_skip_rate=0.1&detail_level=full",
                headers=headers,
            )
            assert res.status_code == 200
            data = res.json()
            assert data["total_matches"] == 1
            track = data["tracks"][0]
            assert track["title"] == "Archangel"
            assert track["jellyfin_item_id"] == "jf-t1"
            assert track["behavior"]["skip_rate"] == 0.0
            assert track["behavior"]["avg_completion_ratio"] == round((1.0 + 1.0 + 0.75) / 3, 3)
            assert track["behavior"]["days_since_last_play"] >= 88
            assert track["vibes"]["vibe_summary"] == "Dark rain."
            assert track["vibes"]["primary_genres"] == ["Future Garage", "Electronic"]
            assert track["vibes"]["confidence"] == 0.91

            # Grounded primary_genres match even when Jellyfin track genres_json only says "Electronic"
            genre_res = await client.get(
                "/api/discovery/tracks?genres=Future%20Garage",
                headers=headers,
            )
            assert genre_res.status_code == 200
            assert [t["title"] for t in genre_res.json()["tracks"]] == ["Archangel"]

            # Skip rate filter catches Track 2 (50% skip rate)
            dp_res = await client.get(
                "/api/discovery/tracks?exclude_artists=burial&include_orphaned=false&detail_level=compact",
                headers=headers,
            )
            assert dp_res.status_code == 200
            assert len(dp_res.json()["tracks"]) == 1
            assert dp_res.json()["tracks"][0]["behavior"]["skip_rate"] == 0.5
            assert "vibe_summary" not in dp_res.json()["tracks"][0]["vibes"]

            # Forgotten favorites
            ff = await client.get(
                "/api/discovery/forgotten-favorites?not_played_since_days=60&min_plays=3",
                headers=headers,
            )
            assert ff.status_code == 200
            assert [t["title"] for t in ff.json()["tracks"]] == ["Archangel"]

            # Recent plays includes skipped event
            rp = await client.get("/api/discovery/recent-plays?limit=10&include_skipped=true", headers=headers)
            assert rp.status_code == 200
            assert len(rp.json()["plays"]) == 6
            assert any(not p["is_qualified"] for p in rp.json()["plays"])

            # Lyrics batch enforces cap of 10 tracks
            many_ids = "&".join(f"track_ids={i}" for i in range(1, 15))
            lyr = await client.get(f"/api/discovery/lyrics?{many_ids}", headers=headers)
            assert lyr.status_code == 200
            assert lyr.json()["capped_at"] == 10
            assert len(lyr.json()["tracks"]) == 10
            assert lyr.json()["tracks"][0]["lines"] == ["Line one", "Line two", "Line three"]

            # On-demand read-only Jellyfin ID resolution backfills orphan track + artist
            resolved = await client.post(
                "/api/discovery/resolve-ids",
                headers=headers,
                json={"artist_ids": [3], "track_ids": [3]},
            )
            assert resolved.status_code == 200
            assert resolved.json()["resolved_artists"][0]["jellyfin_artist_id"] == "jf-artist-orphan"
            assert resolved.json()["resolved_tracks"][0]["jellyfin_item_id"] == "jf-resolved-ghost"

            # Verify persisted to SQLite
            async with app.state.db.connect() as conn:
                t3 = await (
                    await conn.execute("SELECT jellyfin_item_id, is_orphaned FROM tracks WHERE id = 3")
                ).fetchone()
                assert t3["jellyfin_item_id"] == "jf-resolved-ghost"
                assert t3["is_orphaned"] == 0

            # Audit logs recorded REST calls
            async with app.state.db.connect() as conn:
                cnt = (
                    await (
                        await conn.execute(
                            "SELECT COUNT(*) FROM api_audit_log WHERE key_id = ? AND transport = 'rest'",
                            (stats_key["id"],),
                        )
                    ).fetchone()
                )[0]
                assert cnt >= 7
