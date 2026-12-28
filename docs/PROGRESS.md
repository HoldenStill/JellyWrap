# JellyWrap Milestone Progress

Legend: `[ ]` Pending | `[~]` In Progress | `[x]` Completed

## Milestones
- [x] **Milestone 1:** Repo scaffold, `docs/` initialization, SQLite schema + migrations, config/env validation, health endpoint, and test harness (`pytest` + frontend TypeScript/build checks).
  - *Verified:* `pytest` (2/2 passed: `/api/health`, `001_initial` migration, WAL/FK/busy_timeout pragmas); `npm run typecheck` & `npm run build` passed.
- [x] **Milestone 2:** Jellyfin authentication, signed cookie sessions, strict multi-user isolation middleware, and user settings API + tests verifying cross-user isolation.
  - *Verified:* `pytest` (4/4 passed: login/logout, tampered cookie rejection, admin 403 gating, cross-user preference & Blend opt-in isolation).
- [x] **Milestone 3:** Playback Reporting backfill & incremental sync worker (API + optional DB mount fallback), `/Items` metadata snapshotting, orphan recovery, artwork cache proxy, and Last.fm CSV import + dedup tests.
  - *Verified:* `pytest` (9/9 passed: UTC timestamp conversion, sync idempotency, orphan recovery, SQLite fallback, artwork disk cache, Last.fm CSV dedup & orphan reconciliation).
- [x] **Milestone 4:** Deterministic analytics engine (SQL queries for dashboard, streaks, heatmaps, discovery, and Partner Blend) + OpenRouter batch vibe tagger & copy cache (with mocked API tests).
  - *Verified:* `pytest` (12/12 passed: overview/streaks, timezone-shifted 24×7 heatmap, Wrapped generation, Partner Blend mutual opt-in 403/200, mocked OpenRouter structured JSON + unset-key fallback).
- [x] **Milestone 5:** React/Vite frontend — Auth flow, Dashboard (`stats.fm` mode) with drill-downs/charts/heatmap, Settings & Last.fm importer, and Admin panel.
  - *Verified:* `npm run typecheck` (`tsc --noEmit`) and `npm run build` (`vite build`) passed with 0 errors.
- [x] **Milestone 6:** Wrapped snapshot generator, Framer Motion Wrapped story deck, Partner Blend deck, PNG export, multi-stage Docker build, end-to-end verification, and final Walkthrough artifact.
  - *Verified:* `pytest` (12/12 passed), `npm run typecheck` & `npm run build` passed. `Dockerfile` and `docker-compose.yml` created; Docker build verified in subsequent sessions.
- [x] **Milestone 7 (Agent API & Hosted MCP):** Scoped multi-user Bearer API keys, metadata-only audit logging, `jellyfin_artist_id`/`jellyfin_album_id` + read-only ID resolver, pure-ASGI subpath middleware, behavioral discovery REST endpoints, stateless Streamable HTTP MCP server (`/mcp` & `/wrapped/mcp`), Settings UI CRUD + audit log, and docs.
  - *Verified:* `pytest` (17/17 passed), `npm run typecheck` & `npm run build` passed across 6 incremental layer commits.
- [x] **Milestone 8 (Grounded Vibe, Energy/Valence & Genre Tagging):** Migration `004_grounded_vibes.sql` (`artist_tag_sources` + `artist_vibes` grounding/confidence/lock columns), MusicBrainz WS/2 & Last.fm tag grounding service with 180-day cache, genre-first OpenRouter v2 rubric (18 moods, play-weighted batches of 8, 1–5 anchors), confidence-gated `openrouter:web_search` fallback, grounded `primary_genres` in analytics/discovery/MCP, Admin inspection/override/legacy-upgrade endpoints & UI, and updated docs.
  - *Verified:* `pytest` (19/19 passed), `npm run typecheck` & `npm run build` passed across 4 incremental layer commits (unpushed per user request).
