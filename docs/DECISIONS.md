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

## ADR-005: Read-Only JellyWrap MCP Pairing with External Jellyfin MCP
- **Context:** Exposing Jellyfin playlist/library write tools inside JellyWrap would duplicate existing Jellyfin MCP servers and widen the blast radius of `JELLYFIN_ADMIN_API_KEY`.
- **Decision:** Keep JellyWrap's API & MCP strictly read-only toward Jellyfin libraries/playlists, persist/expose real Jellyfin IDs (`jellyfin_item_id`, `jellyfin_album_id`, `jellyfin_artist_id`) and `musicbrainz_id`, and provide on-demand read-only ID resolution.
- **Trade-off:** Agents compose two MCP servers for playlist writes, while JellyWrap stays minimal, safe, and focused on listening intelligence.

## ADR-006: Pure-ASGI Subpath Middleware & Stateless JSON Streamable HTTP MCP
- **Context:** Starlette's `BaseHTTPMiddleware` interferes with streaming cancellation/buffering, and stateful SSE sessions are fragile behind Nginx Proxy Manager and Cloudflare.
- **Decision:** Use a pure-ASGI `SubpathPrefixMiddleware` (handling `/wrapped` → `301 /wrapped/` and `/mcp` ↔ `/mcp/`) and mount `mcp.server.MCPServer` (SDK v2) with `stateless_http=True, json_response=True`.
- **Trade-off:** No server-initiated push notifications over MCP, in exchange for rock-solid proxy/Tailscale reliability and clean single-container operation.

## ADR-007: External Tag Grounding (MusicBrainz + Last.fm) Before Confidence-Gated Web Search
- **Context:** Un-grounded LLM batch tagging (20–30 artists per call with minimal Jellyfin genre hints) produced inaccurate moods, poorly calibrated energy/valence scores, and noisy genres. Running paid `openrouter:web_search` on every artist would be slow and costly.
- **Decision:** Introduce `artist_tag_sources` (180-day SQLite cache) populated from MusicBrainz WS/2 (free, no key, `1.1s` lock) and optional Last.fm `artist.getTopTags` (`0.25s` lock + folksonomy noise filter). Upgrade OpenRouter tagging (`prompt_version = 2`) to play-weighted batches of 8, genre-first evidence priority, 18 controlled moods, and concrete 1–5 energy/valence anchors. Trigger single-artist `openrouter:web_search` only when external tags are empty or `confidence < 0.6` (capped at `OPENROUTER_WEB_MAX_PER_RUN`). Existing rows default to `grounding_source = 'legacy'` and remain intact until upgraded, while `manually_locked = 1` rows are never overwritten by automatic runs.
- **Trade-off:** First-time tagging is slightly slower due to MusicBrainz's 1 req/s limit, in exchange for accurate, auditable, permanently cached genres and far lower web-search spend.
