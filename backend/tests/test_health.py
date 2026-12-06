"""Tests for health endpoint, SQLite WAL mode, and schema migrations."""

import httpx
import pytest

from app.config import Settings
from app.db import create_database


@pytest.mark.asyncio
async def test_health_endpoint_and_migrations(client: httpx.AsyncClient) -> None:
    response = await client.get("/api/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["migration_version"] == "002_clamp_play_duration"
    assert data["sync_state"]["last_synced_rowid"] == "0"

    # Subpath /wrapped redirect and /wrapped/api/health stripping
    redir = await client.get("/wrapped", follow_redirects=False)
    assert redir.status_code == 301
    assert redir.headers["location"] == "/wrapped/"

    sub_health = await client.get("/wrapped/api/health")
    assert sub_health.status_code == 200
    assert sub_health.json()["status"] == "ok"


@pytest.mark.asyncio
async def test_sqlite_wal_and_foreign_keys(test_settings: Settings) -> None:
    db = create_database(test_settings)
    await db.init()
    async with db.connect() as conn:
        wal_row = await (await conn.execute("PRAGMA journal_mode;")).fetchone()
        fk_row = await (await conn.execute("PRAGMA foreign_keys;")).fetchone()
        bt_row = await (await conn.execute("PRAGMA busy_timeout;")).fetchone()
        assert wal_row[0].lower() == "wal"
        assert fk_row[0] == 1
        assert bt_row[0] == 5000
