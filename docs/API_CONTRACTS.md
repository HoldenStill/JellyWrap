# JellyWrap API Contracts

All endpoints under `/api/*`. Auth levels:
- `public`: No authentication required.
- `user`: Valid signed session cookie required (`user_id` derived strictly from session).
- `admin`: Valid session cookie with `is_admin = true` required.

## System
| Method | Path | Auth | Description |
| --- | --- | --- | --- |
| `GET` | `/api/health` | `public` | Returns DB connectivity, migration version, and sync state summary. |

## Authentication & User Preferences
| Method | Path | Auth | Description |
| --- | --- | --- | --- |
| `POST` | `/api/auth/login` | `public` | Body: `{ username, password }`. Verifies against Jellyfin, provisions user, sets `HttpOnly` signed cookie. |
| `POST` | `/api/auth/logout` | `public` | Clears session cookie. |
| `GET` | `/api/auth/me` | `user` | Returns current user profile & preferences. |
| `GET` | `/api/users/me/preferences` | `user` | Returns `{ timezone, min_play_sec, allow_shared_blend }`. |
| `PATCH` | `/api/users/me/preferences` | `user` | Updates current user's `timezone`, `min_play_sec`, or `allow_shared_blend`. |

## Artwork & Audio Proxies
| Method | Path | Auth | Description |
| --- | --- | --- | --- |
| `GET` | `/api/art/{cache_key}` | `user` | Serves cached artwork from `/data/art_cache` or fetches via admin key on miss. |
| `GET` | `/api/audio/{track_id}/preview` | `user` | Proxies audio stream from Jellyfin with `Range` header support. |

## Last.fm CSV Import
| Method | Path | Auth | Description |
| --- | --- | --- | --- |
| `POST` | `/api/imports/lastfm/preview` | `user` | Multipart CSV upload; returns dry-run counts (`total`, `new`, `duplicates`, `orphan_reconciled`). |
| `POST` | `/api/imports/lastfm/commit` | `user` | Multipart CSV upload; commits deduplicated plays & reconciles orphans for current user. |

## Analytics (`stats.fm` Dashboard)
Common query params: `range` (`7d`, `30d`, `6m`, `ytd`, `all`, `custom`), `start` (ISO date), `end` (ISO date).
| Method | Path | Auth | Description |
| --- | --- | --- | --- |
| `GET` | `/api/analytics/overview` | `user` | KPI strip: total minutes, plays, unique artists/tracks, active days, streaks, discovery rate. |
| `GET` | `/api/analytics/top` | `user` | Params: `kind` (`artists`, `albums`, `tracks`), `sort` (`minutes`, `plays`), `limit`. |
| `GET` | `/api/analytics/artist/{artist_id}` | `user` | Artist drill-down: play timeline, top tracks, vibe tags. |
| `GET` | `/api/analytics/album` | `user` | Params: `album_name`, `artist_id` (optional). Album drill-down & track breakdown. |
| `GET` | `/api/analytics/heatmap` | `user` | 24×7 listening clock matrix in user's `timezone`. |
| `GET` | `/api/analytics/vibes` | `user` | Mood distribution & energy/valence trajectory over time. |
| `GET` | `/api/analytics/devices` | `user` | Client & device breakdown. |
| `GET` | `/api/analytics/binges` | `user` | Top binge listening sessions. |

## Wrapped & Partner Blend
| Method | Path | Auth | Description |
| --- | --- | --- | --- |
| `GET` | `/api/wrapped` | `user` | Lists generated `wrapped_snapshots` for current user. |
| `POST` | `/api/wrapped/generate` | `user` | Body: `{ period_key, start?, end? }`. Computes & stores snapshot. |
| `GET` | `/api/wrapped/{period_key}` | `user` | Returns stored Wrapped snapshot for current user. |
| `GET` | `/api/blend/partners` | `user` | Lists eligible partners (both current user and partner have `allow_shared_blend = true`). |
| `GET` | `/api/blend/{partner_user_id}` | `user` | Computes aggregated Partner Blend comparison (403 if either user opted out). |

## Admin
| Method | Path | Auth | Description |
| --- | --- | --- | --- |
| `GET` | `/api/admin/status` | `admin` | Sync state (`last_synced_rowid`, last run, errors), user count, untagged artist queue count. |
| `POST` | `/api/admin/sync` | `admin` | Triggers immediate incremental sync (or full backfill if requested). |
| `POST` | `/api/admin/vibes/tag` | `admin` | Triggers batch OpenRouter vibe tagging for untagged artists. |
| `GET` | `/api/admin/copy` | `admin` | Lists `llm_copy_cache` entries. |
| `PUT` | `/api/admin/copy/{template_key}` | `admin` | Updates a `llm_copy_cache` entry. |
