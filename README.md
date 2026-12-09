# JellyWrap

**Self-hosted, multi-user Jellyfin music analytics, interactive "Wrapped" story decks, and opt-in Partner Blend.**

JellyWrap pairs a live `stats.fm`-style listening dashboard with a full-screen, mobile-first Wrapped story experience, audio previews, Last.fm CSV history import, and optional AI mood/subgenre tagging via OpenRouter—all packaged in a single Docker container backed by SQLite.

> [!NOTE]
> **AI-Built Project Disclaimer:** This project was almost entirely created using **Google Antigravity** agents, with only the ideas and high-level direction coming from [@holdenstill](https://github.com/holdenstill).

---

## Features

- **Live Analytics Dashboard (`stats.fm` mode):** Filter by `7d`, `30d`, `6m`, `YTD`, `All-Time`, or custom dates; sort Top Artists, Albums, and Tracks by minutes or plays; inspect artist timelines, 24×7 listening clock heatmaps, binge sessions, discovery rates, and client/device breakdowns.
- **Interactive Wrapped Story Deck:** Full-screen, tap/swipe/keyboard-navigable 8-slide Wrapped experience (total time & streaks, interactive #1 artist guess & reveal, Top 5 tracks with live audio previews, spinning vinyl #1 album, monthly timeline & biggest day, 24-hour rhythm, sonic aura/subgenres, and shareable PNG poster export).
- **Multi-User & Opt-In Partner Blend:** Users sign in with their existing Jellyfin credentials (`POST /Users/AuthenticateByName`). Data is strictly isolated per session cookie. Two users who both opt in can compare compatibility scores, shared artists/tracks ("who played it first"), mood/energy profiles, and listening-hour overlap without exposing raw timestamps.
- **Automatic Backfill & Metadata Snapshotting:** Automatically backfills historical audio plays from Jellyfin's **Playback Reporting** plugin (or an optional read-only `playback_reporting.db` mount), clamps inflated paused-session durations, snapshots track/artist metadata locally, recovers orphaned tracks, and caches cover art on disk.
- **Last.fm CSV Import:** Per-user CSV importer with dry-run deduplication preview (`±120s` window) and automatic orphan reconciliation.
- **Optional OpenRouter AI Vibe Tagging:** Batch-tags artists with controlled mood tags, subgenres, energy/valence scores (1–5), and personalized Wrapped copy. Degrades gracefully when `OPENROUTER_API_KEY` is unset.

---

## Quickstart (Docker Compose + GHCR)

### 1. Create a directory and `.env`
```bash
mkdir -p jellywrap/data
cd jellywrap
```

Create `.env` (see [`.env.example`](.env.example)):
```env
# Jellyfin Connection
JELLYFIN_URL=http://127.0.0.1:8096
JELLYFIN_ADMIN_API_KEY=your-jellyfin-admin-api-key
JELLYFIN_TZ=America/Chicago

# Optional read-only fallback mount to Playback Reporting SQLite DB
# PLAYBACK_REPORTING_DB_PATH=/jellyfin_data/playback_reporting.db

# Security & Sessions (generate with: openssl rand -hex 32)
SESSION_SECRET=replace-with-a-long-random-secret
# Set to true when serving behind HTTPS
SESSION_SECURE=false

# Storage & Sync
DATA_DIR=/data
SYNC_INTERVAL_MINUTES=15

# Optional OpenRouter Integration (leave blank to disable)
OPENROUTER_API_KEY=
OPENROUTER_MODEL=google/gemini-2.5-flash
```

### 2. Create `docker-compose.yml`
```yaml
services:
  jellywrap:
    image: ghcr.io/holdenstill/jellywrap:latest
    container_name: jellywrap
    restart: unless-stopped
    ports:
      - "8000:8000"
    env_file:
      - .env
    volumes:
      - ./data:/data
      # Optional read-only fallback mount:
      # - /path/to/jellyfin/data/playback_reporting.db:/jellyfin_data/playback_reporting.db:ro
```

### 3. Start the container
```bash
docker compose pull
docker compose up -d
```
Open `http://localhost:8000` (or `http://<server-ip>:8000`) and sign in with your Jellyfin username and password.

---

## Reverse Proxy & Subpath Hosting (`/wrapped`)

JellyWrap natively supports being served at `/` **or** under the `/wrapped` subpath (with automatic `301` redirect from `/wrapped` → `/wrapped/`).

Example Nginx configuration alongside Jellyfin at `/`:
```nginx
location /wrapped {
    proxy_pass http://127.0.0.1:8000;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_buffering off;
    client_max_body_size 50M;
}
```
> When serving over HTTPS, set `SESSION_SECURE=true` in `.env`. If using Cloudflare in front of your domain, add a Cache Rule to bypass cache for `/wrapped/*` (or purge cache after upgrades).

---

## Environment Variables

| Variable | Required | Default | Description |
| --- | --- | --- | --- |
| `JELLYFIN_URL` | Yes | `http://localhost:8096` | Base URL of your Jellyfin server |
| `JELLYFIN_ADMIN_API_KEY` | Yes | `""` | Jellyfin API key used server-side for sync, metadata, art, and audio proxies |
| `JELLYFIN_TZ` | Yes | `UTC` | IANA timezone of your Jellyfin server (for Playback Reporting timestamps) |
| `SESSION_SECRET` | Yes | — | Random secret used to sign `HttpOnly` session cookies |
| `SESSION_SECURE` | No | `false` | Set `true` when served over HTTPS |
| `DATA_DIR` | No | `/data` | Directory for SQLite `app.db` and `art_cache/` |
| `SYNC_INTERVAL_MINUTES` | No | `15` | Background Playback Reporting poll interval |
| `PLAYBACK_REPORTING_DB_PATH` | No | `""` | Optional read-only path to `playback_reporting.db` fallback |
| `OPENROUTER_API_KEY` | No | `""` | Optional OpenRouter API key for AI artist vibe tagging & Wrapped copy |
| `OPENROUTER_MODEL` | No | `google/gemini-2.5-flash` | OpenRouter model supporting strict JSON schema |

---

## Tech Stack & Architecture

- **Backend:** Python 3.12, FastAPI, Uvicorn, `httpx`, `aiosqlite`, SQLite (`WAL` mode + serialized background writes)
- **Frontend:** React, TypeScript, Vite, Tailwind CSS, Framer Motion, Recharts, `html-to-image`
- **Docs:** See [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md), [`docs/API_CONTRACTS.md`](docs/API_CONTRACTS.md), and [`docs/DECISIONS.md`](docs/DECISIONS.md).

## Local Development

```bash
# Backend tests
cd backend
python -m venv .venv
source .venv/bin/activate  # or .venv\Scripts\activate on Windows
pip install -e ".[dev]"
pytest tests -v

# Frontend typecheck & build
cd ../frontend
npm ci
npm run typecheck
npm run build
```

## License

MIT — see [LICENSE](LICENSE).
