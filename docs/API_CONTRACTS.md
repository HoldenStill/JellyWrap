# JellyWrap API Contracts

All endpoints under `/api/*`. Auth levels:
- `public`: No authentication required.
- `user`: Valid signed session cookie required (`user_id` derived strictly from session).
- `user | bearer`: Valid session cookie **or** `Authorization: Bearer jw_...` API key with required scope (`stats:read`, `blend:read`, or `admin`). Multi-user API keys may pass optional `?user=<user_id|username>`.
- `admin`: Valid session cookie with `is_admin = true` (or Bearer key with `admin` scope where noted).

## API Keys & Audit Log (`cookie only`)
| Method | Path | Auth | Description |
| --- | --- | --- | --- |
| `GET` | `/api/keys` | `user` | List own API keys (admins may pass `?all=true`). |
| `GET` | `/api/keys/users` | `admin` | List Jellyfin users available for multi-user key scoping. |
| `POST` | `/api/keys` | `user` | Create scoped API key (returns plaintext `token` once). Non-admins restricted to own user and non-admin scopes. |
| `DELETE` | `/api/keys/{key_id}` | `user` | Revoke API key (owner or admin). |
| `GET` | `/api/keys/{key_id}/logs` | `user` | Metadata-only audit log entries for key (owner or admin). |

## Agent Discovery & Behavioral Endpoints (`user | bearer: stats:read`)
| Method | Path | Auth | Description |
| --- | --- | --- | --- |
| `GET` | `/api/discovery/users` | `stats:read` | List users accessible to the current session/API key. |
| `GET` | `/api/discovery/tracks` | `stats:read` | Composable search combining vibes, metadata, behavioral signals (`skip_rate`, `avg_completion_ratio`, `time_of_day_affinity`, `days_since_last_play`), and Jellyfin IDs. Max `limit=200`. |
| `GET` | `/api/discovery/forgotten-favorites` | `stats:read` | High-play, low-skip tracks unplayed in N days. |
| `GET` | `/api/discovery/recent-plays` | `stats:read` | Recent play events including completion ratios and skipped flag. |
| `GET` | `/api/discovery/lyrics` | `stats:read` | Fetch lyrics lines for up to 10 `track_ids` per call. |
| `POST` | `/api/discovery/resolve-ids` | `stats:read` | Read-only Jellyfin lookup & cache backfill for missing artist/album/orphan track IDs (max 25 lookups). |

## Hosted MCP Server (`Streamable HTTP`)
- **Paths:** `/mcp` and `/wrapped/mcp` (enabled by default via `MCP_ENABLED=true`, stateless JSON response mode)
- **Auth:** `Authorization: Bearer jw_...` API key
- **Tools:** `list_accessible_users`, `get_listening_overview`, `get_top_items`, `get_artist_detail`, `get_album_detail`, `get_listening_habits`, `get_vibe_profile` (includes grounded `top_genres` + `top_subgenres`), `get_monthly_timeline`, `get_wrapped_summary`, `search_tracks`, `get_forgotten_favorites`, `get_recent_plays`, `get_track_lyrics`, `resolve_jellyfin_ids`, `get_blend_summary` (`blend:read`), `get_sync_status` (`admin`), `trigger_sync` (`admin`), `trigger_vibe_tagging` (`admin`; supports `mode`, `artist_ids`, `force_refresh_sources`, `limit`).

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
| `GET` | `/api/admin/status` | `admin` | Sync state (`last_synced_rowid`, last run, errors), user/play counts, `untagged_artists`, `legacy_vibes_count`, `low_confidence_count`, and source status (`openrouter_configured`, `lastfm_configured`, `musicbrainz_enabled`, `web_fallback_enabled`). |
| `POST` | `/api/admin/sync` | `admin` | Triggers immediate incremental sync (or full backfill if requested). |
| `POST` | `/api/admin/vibes/tag` | `admin` | Body (optional): `{ mode: "untagged" | "upgrade_legacy" | "artist_ids", artist_ids?, force_refresh_sources?, limit? (1–50) }`. Triggers grounded MusicBrainz/Last.fm + OpenRouter vibe/genre tagging (skips `manually_locked = 1` on `upgrade_legacy`). |
| `GET` | `/api/admin/vibes/inspect/{artist_id}` | `admin` | Returns synthesized `artist_vibes` alongside raw cached `musicbrainz_genres`, `musicbrainz_tags`, `lastfm_tags`, and `jellyfin_genres`. |
| `PUT` | `/api/admin/vibes/{artist_id}` | `admin` | Body: `{ primary_genres, subgenres, moods, energy (1–5), valence (1–5), vibe_summary?, manually_locked? (default true) }`. Manual override setting `grounding_source = 'manual'` and `confidence = 1.0`. |
| `GET` | `/api/admin/copy` | `admin` | Lists `llm_copy_cache` entries. |
| `PUT` | `/api/admin/copy/{template_key}` | `admin` | Updates a `llm_copy_cache` entry. |
