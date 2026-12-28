"""Tests for MusicBrainz & Last.fm tag grounding, noise filtering, and SQLite caching."""

import json

import httpx
import pytest

from app.config import Settings
from app.db import create_database
from app.services.tag_grounding import fetch_and_cache_artist_tags, filter_folksonomy_tags


def test_filter_folksonomy_tags_removes_noise_and_self_name() -> None:
    raw = [
        {"name": "post-rock", "count": 100},
        {"name": "seen live", "count": 95},
        {"name": "Favorites", "count": 80},
        {"name": "2000s", "count": 70},
        {"name": "under 2000 listeners", "count": 50},
        {"name": "Godspeed You! Black Emperor", "count": 60},
        {"name": "atmospheric", "count": 42},
        {"name": "obscure-typo-tag", "count": 2},  # Dropped because max_seen >= 20
    ]
    cleaned = filter_folksonomy_tags(raw, artist_name="Godspeed You! Black Emperor")
    assert [t["name"] for t in cleaned] == ["post-rock", "atmospheric"]


@pytest.mark.asyncio
async def test_fetch_and_cache_musicbrainz_and_lastfm(test_settings: Settings) -> None:
    test_settings.lastfm_api_key = "lfm-test-key"
    test_settings.musicbrainz_enabled = True

    db = create_database(test_settings)
    await db.init()

    async with db.write_lock:
        async with db.connect() as conn:
            await conn.execute(
                "INSERT INTO artists (id, name, normalized_name, musicbrainz_id) VALUES (1, 'Deftones', 'deftones', NULL)"
            )
            await conn.commit()

    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        calls.append(url)
        if "musicbrainz.org/ws/2/artist?" in url:
            assert "JellyWrap" in request.headers.get("User-Agent", "")
            return httpx.Response(
                200,
                json={"artists": [{"id": "mbid-deftones", "name": "Deftones", "score": 100}]},
            )
        if "musicbrainz.org/ws/2/artist/mbid-deftones" in url:
            return httpx.Response(
                200,
                json={
                    "genres": [
                        {"name": "alternative metal", "count": 12},
                        {"name": "nu metal", "count": 9},
                        {"name": "shoegaze", "count": 5},
                    ],
                    "tags": [{"name": "dreamy", "count": 4}, {"name": "seen live", "count": 99}],
                },
            )
        if "ws.audioscrobbler.com" in url:
            return httpx.Response(
                200,
                json={
                    "toptags": {
                        "tag": [
                            {"name": "alternative metal", "count": 100},
                            {"name": "seen live", "count": 88},
                            {"name": "Deftones", "count": 77},
                            {"name": "shoegaze", "count": 64},
                            {"name": "atmospheric", "count": 41},
                        ]
                    }
                },
            )
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as mock_http:
        artists = [{"artist_id": 1, "name": "Deftones", "musicbrainz_id": None}]
        first = await fetch_and_cache_artist_tags(
            db, artists, test_settings, http_client=mock_http
        )
        assert [g["name"] for g in first[1]["musicbrainz_genres"]] == [
            "alternative metal",
            "nu metal",
            "shoegaze",
        ]
        assert [t["name"] for t in first[1]["musicbrainz_tags"]] == ["dreamy"]
        assert [t["name"] for t in first[1]["lastfm_tags"]] == [
            "alternative metal",
            "shoegaze",
            "atmospheric",
        ]
        assert len(calls) == 3

        # Backfilled MBID on artists table
        async with db.connect() as conn:
            row = await (
                await conn.execute("SELECT musicbrainz_id FROM artists WHERE id = 1")
            ).fetchone()
            assert row["musicbrainz_id"] == "mbid-deftones"

        # Second call served strictly from SQLite cache (0 new HTTP calls)
        second = await fetch_and_cache_artist_tags(
            db, artists, test_settings, http_client=mock_http
        )
        assert second[1]["lastfm_tags"] == first[1]["lastfm_tags"]
        assert len(calls) == 3

        # Force refresh re-fetches using backfilled MBID (2 calls: MB lookup + LFM)
        await fetch_and_cache_artist_tags(
            db,
            [{"artist_id": 1, "name": "Deftones", "musicbrainz_id": "mbid-deftones"}],
            test_settings,
            force_refresh=True,
            http_client=mock_http,
        )
        assert len(calls) == 5
