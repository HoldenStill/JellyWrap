"""SQLite database management, WAL configuration, write lock, and migrations."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import aiosqlite

from app.config import Settings

MIGRATIONS_DIR = Path(__file__).parent / "migrations"


class Database:
    """Async SQLite manager with WAL mode and serialized background writes."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.write_lock = asyncio.Lock()

    @asynccontextmanager
    async def connect(self) -> AsyncIterator[aiosqlite.Connection]:
        """Open a configured SQLite connection with WAL, FKs, and busy timeout."""
        conn = await aiosqlite.connect(self.db_path)
        conn.row_factory = aiosqlite.Row
        try:
            await conn.execute("PRAGMA journal_mode = WAL;")
            await conn.execute("PRAGMA foreign_keys = ON;")
            await conn.execute("PRAGMA busy_timeout = 5000;")
            yield conn
        finally:
            await conn.close()

    async def init(self) -> str:
        """Ensure data directories exist and apply pending SQL migrations."""
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        async with self.write_lock:
            async with self.connect() as conn:
                await conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS schema_migrations (
                        version TEXT PRIMARY KEY,
                        applied_at TEXT NOT NULL
                    );
                    """
                )
                await conn.commit()

                cursor = await conn.execute("SELECT version FROM schema_migrations")
                applied = {row["version"] for row in await cursor.fetchall()}

                migration_files = sorted(MIGRATIONS_DIR.glob("*.sql"))
                latest_version = "000"
                for path in migration_files:
                    version = path.stem
                    latest_version = version
                    if version in applied:
                        continue
                    sql = path.read_text(encoding="utf-8")
                    await conn.executescript(sql)
                    await conn.execute(
                        """
                        INSERT INTO schema_migrations (version, applied_at)
                        VALUES (?, strftime('%Y-%m-%dT%H:%M:%SZ', 'now'));
                        """,
                        (version,),
                    )
                    await conn.commit()

                return latest_version


def create_database(settings: Settings) -> Database:
    """Create a Database instance from settings."""
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    settings.art_cache_dir.mkdir(parents=True, exist_ok=True)
    return Database(settings.db_path)
