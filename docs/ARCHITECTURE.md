# JellyWrap Architecture

## Overview
JellyWrap is a self-hosted, multi-user Jellyfin music analytics and "Wrapped" web application packaged as a single multi-stage Docker container. FastAPI serves both the `/api/*` backend and the compiled React + Vite static SPA.

## System Components
1. **Frontend SPA (`frontend/`):** React, TypeScript, Vite, Tailwind CSS, Framer Motion, Recharts, `html-to-image`. Communicates with FastAPI via `/api/*` using an `HttpOnly` signed session cookie.
2. **FastAPI Backend (`backend/app/`):**
   - **Auth & Isolation (`auth.py`, `routers/auth.py`, `routers/users.py`):** Verifies Jellyfin credentials via `POST /Users/AuthenticateByName`, issues signed cookies (`SESSION_SECRET`), and derives `user_id` exclusively from the verified session cookie.
   - **Sync & Backfill Worker (`services/sync_worker.py`, `services/playback_reporting_query.py`):** Single-writer `asyncio.Lock` background loop polling Playback Reporting every 15 minutes (or reading `PLAYBACK_REPORTING_DB_PATH` fallback), snapshotting `/Items` metadata, and recovering orphaned plays.
   - **Artwork Proxy & Cache (`services/artwork.py`, `routers/artwork.py`):** Fetches Jellyfin artwork server-side with `JELLYFIN_ADMIN_API_KEY` and caches files under `/data/art_cache`.
   - **Analytics & Blend Engine (`services/analytics.py`, `services/blend.py`):** Deterministic SQLite queries (CTEs, window functions) scoped to `session_user_id` (or mutually opted-in users for Partner Blend).
   - **Grounded Vibe & Genre Tagger (`services/tag_grounding.py`, `services/openrouter.py`):** Fetches and caches MusicBrainz WS/2 genres/tags (rate-limited, 180-day TTL) and optional Last.fm `artist.getTopTags` (folksonomy-filtered), then batches play-weighted artists (default 8 per request) through OpenRouter with a genre-first v2 rubric, 18 controlled moods, calibrated 1–5 energy/valence anchors, and strict JSON schema + `response-healing`. Falls back to single-artist `openrouter:web_search` only when external tags are missing or `confidence < 0.6` (capped per run). Stores results in `artist_vibes` and shared phrases in `llm_copy_cache`.

## SQLite Configuration & Write Serialization
- Stored at `/data/app.db` (configurable via `DATA_DIR`).
- Connection pragmas on every connection: `PRAGMA journal_mode = WAL; PRAGMA foreign_keys = ON; PRAGMA busy_timeout = 5000;`.
- All background write transactions (sync worker + OpenRouter vibe tagging) acquire a shared `asyncio.Lock` (`db.write_lock`) and use short-lived transactions so concurrent API reads never encounter `database is locked`.

## Database Schema
- `users`: `jellyfin_user_id` (PK), `username`, `display_name`, `is_admin`, `timezone`, `min_play_sec`, `allow_shared_blend`, `last_login_at`
- `artists`: `id` (PK), `name`, `normalized_name`, `musicbrainz_id`, `art_cache_key`
- `tracks`: `id` (PK), `jellyfin_item_id`, `title`, `album_name`, `duration_sec`, `release_year`, `genres_json`, `musicbrainz_id`, `is_orphaned`
- `track_artists`: `track_id`, `artist_id`, `role`
- `play_events`: `id` (PK), `user_id`, `track_id`, `played_at_utc`, `play_duration_sec`, `client_name`, `device_name`, `source`, `source_row_id`, `is_qualified`
- `artist_tag_sources`: `artist_id` (PK), `musicbrainz_genres_json`, `musicbrainz_tags_json`, `lastfm_tags_json`, `fetched_at`
- `artist_vibes`: `artist_id` (PK), `primary_genres_json`, `moods_json`, `subgenres_json`, `energy`, `valence`, `confidence`, `grounding_source`, `manually_locked`, `prompt_version`, `vibe_summary`, `model_used`, `tagged_at`
- `wrapped_snapshots`: `id` (PK), `user_id`, `period_key`, `payload_json`, `generated_at`
- `llm_copy_cache`: `template_key` (PK), `copy_json`, `generated_at`
- `sync_state`: `key` (PK), `value`, `updated_at`
- `api_keys`: `id` (PK), `owner_user_id`, `name`, `key_prefix`, `key_hash` (UNIQUE SHA-256), `scopes_json`, `allowed_user_ids_json`, `expires_at`, `revoked_at`, `last_used_at`, `created_at`
- `api_audit_log`: `id` (PK), `key_id`, `target_user_id`, `transport` (`rest`|`mcp`), `action`, `status_code`, `duration_ms`, `created_at`
- `schema_migrations`: `version` (PK), `applied_at`

## Agent API & Hosted MCP Layer
- Pure-ASGI `SubpathPrefixMiddleware` replaces `BaseHTTPMiddleware` so streaming responses (audio previews, MCP Streamable HTTP) are never buffered or broken.
- `MCPServer` (official `mcp` v2 SDK) runs in stateless JSON Streamable HTTP mode mounted at `/mcp` (also served at `/wrapped/mcp`), guarded by `MCPBearerAuthMiddleware`.
- API keys stay read-only toward Jellyfin (except explicit `admin`-scoped sync/vibe triggers) and return real Jellyfin IDs (`jellyfin_item_id`, `jellyfin_album_id`, `jellyfin_artist_id`) to pair with external Jellyfin MCP tools.
