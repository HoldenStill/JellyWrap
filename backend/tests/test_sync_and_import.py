"""Tests for Playback Reporting sync, orphan recovery, artwork cache, and Last.fm CSV import."""

import sqlite3
from pathlib import Path
from typing import Any

import httpx
import pytest
import pytest_asyncio

from app.config import Settings
from app.main import create_app
from app.services.jellyfin_client import JellyfinAuthResult
from app.services.lastfm_import import process_lastfm_import
from app.services.sync_worker import SyncWorker, parse_jellyfin_timestamp


class MockJellyfinSyncClient:
    """Mock JellyfinClient for sync & artwork tests."""

    def __init__(self, pr_rows: list[dict[str, Any]], items: dict[str, dict[str, Any]]) -> None:
        self.pr_rows = pr_rows
        self.items = items
        self.art_fetches = 0

    async def authenticate_user(self, username: str, password: str) -> JellyfinAuthResult:
        return JellyfinAuthResult(
            user_id="jf-alice", username=username, display_name=username, is_admin=True
        )

    async def get_users(self) -> list[dict[str, Any]]:
        return [{"Id": "jf-alice", "Name": "alice", "Policy": {"IsAdministrator": True}}]

    async def query_playback_reporting(self, sql: str) -> list[dict[str, Any]]:
        # Parse ROWID > N from isolated query
        marker = "ROWID > "
        idx = sql.find(marker)
        last_rowid = int(sql[idx + len(marker) :].split()[0]) if idx != -1 else 0
        return [r for r in self.pr_rows if int(r["row_id"]) > last_rowid]

    async def get_items_batch(self, item_ids: list[str]) -> list[dict[str, Any]]:
        return [self.items[iid] for iid in item_ids if iid in self.items]

    async def fetch_artwork(self, item_id: str, image_type: str = "Primary") -> tuple[bytes, str] | None:
        self.art_fetches += 1
        return b"\x89PNG\r\n\x1a\nfake-png-bytes", "image/png"

    async def get_artist_by_name(self, name: str) -> dict[str, Any] | None:
        if name == "Daft Punk":
            return {"Id": "jf-artist-dp", "ImageTags": {"Primary": "tag-1"}, "ProviderIds": {}}
        return None


@pytest.mark.asyncio
async def test_timestamp_conversion_to_utc() -> None:
    # America/Chicago in winter (UTC-6)
    utc_str = parse_jellyfin_timestamp("2025-01-15 18:30:00", "America/Chicago")
    assert utc_str == "2025-01-16T00:30:00Z"


@pytest.mark.asyncio
async def test_sync_idempotency_and_orphan_recovery(test_settings: Settings) -> None:
    pr_rows = [
        {
            "row_id": 1,
            "DateCreated": "2025-01-15 18:00:00",
            "UserId": "jf-alice",
            "ItemId": "item-1",
            "ItemName": "Daft Punk - Harder Better Faster Stronger",
            "PlayDuration": 220,
            "ClientName": "Jellyfin Web",
            "DeviceName": "Firefox",
        },
        {
            "row_id": 2,
            "DateCreated": "2025-01-15 18:05:00",
            "UserId": "jf-alice",
            "ItemId": "deleted-item-99",
            "ItemName": "Boards of Canada - Roygbiv",
            "PlayDuration": 140,
            "ClientName": "Finamp",
            "DeviceName": "iPhone",
        },
        {
            "row_id": 3,
            "DateCreated": "2025-01-15 18:10:00",
            "UserId": "jf-alice",
            "ItemId": "item-1",
            "ItemName": "Daft Punk - Harder Better Faster Stronger",
            "PlayDuration": 5,  # Skipped (< 30s and < 50%)
            "ClientName": "Jellyfin Web",
            "DeviceName": "Firefox",
        },
        {
            "row_id": 4,
            "DateCreated": "2025-01-15 19:00:00",
            "UserId": "jf-alice",
            "ItemId": "item-1",
            "ItemName": "Daft Punk - Harder Better Faster Stronger",
            "PlayDuration": 1539695,  # Inflated Finamp paused session -> clamped to 224s
            "ClientName": "Finamp",
            "DeviceName": "iPhone",
        },
    ]
    items = {
        "item-1": {
            "Id": "item-1",
            "Name": "Harder Better Faster Stronger",
            "Album": "Discovery",
            "AlbumId": "album-1",
            "ProductionYear": 2001,
            "RunTimeTicks": 224_000_0000,
            "Genres": ["Electronic", "French House"],
            "Artists": ["Daft Punk"],
            "AlbumArtist": "Daft Punk",
            "ProviderIds": {"MusicBrainzTrack": "mbid-1"},
        }
    }

    app = create_app(test_settings, enable_scheduler=False)
    async with app.router.lifespan_context(app):
        mock_jf = MockJellyfinSyncClient(pr_rows, items)
        worker = SyncWorker(app.state.db, mock_jf, test_settings)

        res1 = await worker.run_sync()
        assert res1["inserted"] == 4
        assert res1["last_synced_rowid"] == 4

        # Second sync should be strictly idempotent (0 new rows)
        res2 = await worker.run_sync()
        assert res2["inserted"] == 0
        assert res2["last_synced_rowid"] == 4

        async with app.state.db.connect() as conn:
            plays = await (
                await conn.execute(
                    "SELECT play_duration_sec, is_qualified FROM play_events ORDER BY source_row_id"
                )
            ).fetchall()
            assert [p["is_qualified"] for p in plays] == [1, 1, 0, 1]
            assert plays[3]["play_duration_sec"] == 224

            orphan = await (
                await conn.execute(
                    "SELECT title, is_orphaned FROM tracks WHERE jellyfin_item_id = 'deleted-item-99'"
                )
            ).fetchone()
            assert orphan["title"] == "Roygbiv"
            assert orphan["is_orphaned"] == 1

            # Verify Jellyfin album & artist IDs are persisted
            dp_track = await (
                await conn.execute(
                    "SELECT jellyfin_album_id FROM tracks WHERE jellyfin_item_id = 'item-1'"
                )
            ).fetchone()
            assert dp_track["jellyfin_album_id"] == "album-1"
            dp_artist = await (
                await conn.execute(
                    "SELECT jellyfin_artist_id FROM artists WHERE normalized_name = 'daft punk'"
                )
            ).fetchone()
            assert dp_artist["jellyfin_artist_id"] == "jf-artist-dp"


@pytest.mark.asyncio
async def test_playback_reporting_sqlite_fallback(test_settings: Settings, tmp_path: Path) -> None:
    pr_db = tmp_path / "playback_reporting.db"
    conn = sqlite3.connect(pr_db)
    conn.execute(
        """
        CREATE TABLE PlaybackActivity (
            DateCreated TEXT, UserId TEXT, ItemId TEXT, ItemType TEXT,
            ItemName TEXT, PlayDuration INTEGER, ClientName TEXT, DeviceName TEXT
        )
        """
    )
    conn.execute(
        """
        INSERT INTO PlaybackActivity VALUES
        ('2025-02-01 12:00:00', 'jf-alice', 'item-fb', 'Audio', 'Nujabes - Feather', 180, 'Web', 'Chrome')
        """
    )
    conn.commit()
    conn.close()

    test_settings.playback_reporting_db_path = str(pr_db)

    class FailingPRClient(MockJellyfinSyncClient):
        async def query_playback_reporting(self, sql: str) -> list[dict[str, Any]]:
            raise RuntimeError("Plugin endpoint unavailable")

    app = create_app(test_settings, enable_scheduler=False)
    async with app.router.lifespan_context(app):
        worker = SyncWorker(app.state.db, FailingPRClient([], {}), test_settings)
        res = await worker.run_sync()
        assert res["inserted"] == 1
        assert res["last_synced_rowid"] == 1


@pytest.mark.asyncio
async def test_artwork_proxy_disk_cache(test_settings: Settings) -> None:
    app = create_app(test_settings, enable_scheduler=False)
    async with app.router.lifespan_context(app):
        mock_jf = MockJellyfinSyncClient([], {})
        app.state.jellyfin_client = mock_jf

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            await client.post("/api/auth/login", json={"username": "alice", "password": "pw"})
            r1 = await client.get("/api/art/item_album-1")
            assert r1.status_code == 200
            assert r1.headers["content-type"] == "image/png"
            assert mock_jf.art_fetches == 1

            # Second request served from disk cache
            r2 = await client.get("/api/art/item_album-1")
            assert r2.status_code == 200
            assert mock_jf.art_fetches == 1


@pytest.mark.asyncio
async def test_lastfm_csv_dedup_and_orphan_reconciliation(test_settings: Settings) -> None:
    pr_rows = [
        {
            "row_id": 1,
            "DateCreated": "2025-01-15 18:05:00",  # 2025-01-16T00:05:00Z (uts 1736985900)
            "UserId": "jf-alice",
            "ItemId": "deleted-item-99",
            "ItemName": "Boards of Canada - Roygbiv",
            "PlayDuration": 140,
            "ClientName": "Finamp",
            "DeviceName": "iPhone",
        }
    ]
    app = create_app(test_settings, enable_scheduler=False)
    async with app.router.lifespan_context(app):
        worker = SyncWorker(app.state.db, MockJellyfinSyncClient(pr_rows, {}), test_settings)
        await worker.run_sync()

        # 1) Exact orphan match within ±120s (uts 1736985930 = +30s) -> reconciled!
        # 2) Historical scrobble from 2024 -> new play!
        csv_data = (
            "artist,album,track,uts\n"
            "Boards of Canada,Music Has the Right to Children,Roygbiv,1736985930\n"
            "Aphex Twin,Selected Ambient Works 85-92,Xtal,1704067200\n"
        )
        preview = await process_lastfm_import(app.state.db, "jf-alice", csv_data, commit=False)
        assert preview["total_parsed"] == 2
        assert preview["orphan_reconciled"] == 1
        assert preview["new_plays"] == 1
        assert preview["duplicates"] == 0

        committed = await process_lastfm_import(app.state.db, "jf-alice", csv_data, commit=True)
        assert committed["committed"] is True

        # Re-importing same CSV should detect both as duplicates
        second = await process_lastfm_import(app.state.db, "jf-alice", csv_data, commit=False)
        assert second["new_plays"] == 0
        assert second["duplicates"] == 2
