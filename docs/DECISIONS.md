# Architecture Decision Records (ADRs)

## ADR-001: `aiosqlite` + Versioned SQL Migrations over SQLAlchemy/Alembic
- **Context:** Analytics queries (24×7 heatmaps, streaks, binge sessions, discovery rates, Partner Blend) rely heavily on SQLite CTEs, window functions, and `json_each`.
- **Decision:** Use `aiosqlite` directly with a `schema_migrations` table and numbered `.sql` files under `backend/app/migrations/`.
- **Trade-off:** Slightly more manual SQL boilerplate for CRUD, in exchange for zero ORM impedance, predictable query plans, and simpler async connection/pragma management.

## ADR-002: Single-Writer `asyncio.Lock` for Background SQLite Writes
- **Context:** Background sync (every 15m) and OpenRouter batch vibe tagging write to SQLite while API requests read concurrently.
- **Decision:** Enable SQLite `WAL` mode + `PRAGMA busy_timeout = 5000`, and serialize all background writes through a shared `asyncio.Lock` with short-lived transactions.
- **Trade-off:** Background tasks wait briefly on each other during writes, preventing `database is locked` errors for concurrent API readers.

## ADR-003: Isolated Playback Reporting SQL Query
- **Context:** Jellyfin's Playback Reporting plugin schema can vary slightly across versions.
- **Decision:** Isolate the exact SQL query string and column casing (`ROWID`, `DateCreated`, `UserId`, `ItemId`, `ItemName`, `PlayDuration`, `ClientName`, `DeviceName`, `ItemType = 'Audio'`) in `backend/app/services/playback_reporting_query.py`.
- **Trade-off:** Easy single-file inspection and adjustment against any live Jellyfin instance.

## ADR-004: Configurable `SESSION_SECURE` Default for Local Self-Hosting
- **Context:** Many self-hosters test locally over `http://localhost:8000` before placing the container behind an HTTPS reverse proxy.
- **Decision:** Default `SESSION_SECURE=false` in `.env.example` with a prominent comment to enable `true` in production HTTPS deployments.
