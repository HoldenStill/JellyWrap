"""Composable discovery, behavioral signal, recent-play, and lyric-batch services."""

import json
import random
from datetime import datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo

from app.db import Database
from app.services.analytics import resolve_date_range
from app.services.id_resolver import resolve_missing_ids
from app.services.jellyfin_client import JellyfinClient

MAX_DISCOVERY_LIMIT = 200
MAX_LYRIC_TRACKS = 10


def _bucket_time_of_day(hour: int) -> str:
    if 5 <= hour < 12:
        return "morning"
    if 12 <= hour < 17:
        return "afternoon"
    if 17 <= hour < 22:
        return "evening"
    return "night"


def _parse_iso_utc(ts: str) -> datetime:
    dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _normalize_list(items: list[str] | None) -> list[str]:
    if not items:
        return []
    out: list[str] = []
    for raw in items:
        for part in str(raw).split(","):
            val = part.strip().lower()
            if val and val not in out:
                out.append(val)
    return out


async def search_tracks(
    db: Database,
    user_id: str,
    tz_name: str,
    *,
    jf_client: JellyfinClient | None = None,
    query: str | None = None,
    moods: list[str] | None = None,
    match_mode: str = "any",
    subgenres: list[str] | None = None,
    genres: list[str] | None = None,
    energy_min: int | None = None,
    energy_max: int | None = None,
    valence_min: int | None = None,
    valence_max: int | None = None,
    year_min: int | None = None,
    year_max: int | None = None,
    artist_ids: list[int] | None = None,
    artist_names: list[str] | None = None,
    exclude_artists: list[str] | None = None,
    min_plays: int | None = None,
    max_plays: int | None = None,
    max_skip_rate: float | None = None,
    min_completion_ratio: float | None = None,
    time_of_day: str | None = None,
    not_played_since_days: int | None = None,
    played_within_days: int | None = None,
    include_orphaned: bool = True,
    min_play_sec: int | None = None,
    range_key: str = "all",
    start: str | None = None,
    end: str | None = None,
    sort_by: str = "plays",
    sort_dir: str = "desc",
    limit: int = 25,
    offset: int = 0,
    detail_level: str = "compact",
    include_vibes: bool = True,
    include_behavior: bool = True,
    resolve_missing: bool = False,
) -> dict[str, Any]:
    """Flexible, composable track search with artist vibes & play-derived behavioral signals."""
    tz = ZoneInfo(tz_name)
    now_utc = datetime.now(timezone.utc)
    start_utc, end_utc = resolve_date_range(range_key, tz_name, start, end)

    pe_clauses = ["pe.user_id = ?"]
    pe_params: list[Any] = [user_id]
    if start_utc:
        pe_clauses.append("pe.played_at_utc >= ?")
        pe_params.append(start_utc)
    if end_utc:
        pe_clauses.append("pe.played_at_utc <= ?")
        pe_params.append(end_utc)

    qual_expr = (
        f"CASE WHEN pe.play_duration_sec >= {int(min_play_sec)} THEN 1 ELSE 0 END"
        if min_play_sec is not None
        else "pe.is_qualified"
    )

    t_clauses = ["1=1"]
    if not include_orphaned:
        t_clauses.append("t.is_orphaned = 0")
    if year_min is not None:
        t_clauses.append("t.release_year >= ?")
        pe_params.append(int(year_min))
    if year_max is not None:
        t_clauses.append("t.release_year <= ?")
        pe_params.append(int(year_max))

    async with db.connect() as conn:
        rows = await (
            await conn.execute(
                f"""
                SELECT
                    t.id AS track_id,
                    t.jellyfin_item_id,
                    t.jellyfin_album_id,
                    t.musicbrainz_id,
                    t.title,
                    t.album_name,
                    t.duration_sec,
                    t.release_year,
                    t.genres_json,
                    t.is_orphaned,
                    MIN(a.id) AS artist_id,
                    MIN(a.name) AS artist_name,
                    MIN(a.jellyfin_artist_id) AS jellyfin_artist_id,
                    MIN(a.musicbrainz_id) AS artist_musicbrainz_id,
                    GROUP_CONCAT(DISTINCT a.name) AS all_artist_names,
                    GROUP_CONCAT(DISTINCT a.id) AS all_artist_ids,
                    MIN(av.primary_genres_json) AS primary_genres_json,
                    MIN(av.moods_json) AS moods_json,
                    MIN(av.subgenres_json) AS subgenres_json,
                    AVG(av.energy) AS energy,
                    AVG(av.valence) AS valence,
                    AVG(av.confidence) AS confidence,
                    MIN(av.grounding_source) AS grounding_source,
                    MIN(av.vibe_summary) AS vibe_summary,
                    pe.played_at_utc,
                    pe.play_duration_sec,
                    {qual_expr} AS qualified_flag
                FROM play_events pe
                JOIN tracks t ON t.id = pe.track_id
                LEFT JOIN track_artists ta ON ta.track_id = t.id AND ta.role = 'artist'
                LEFT JOIN artists a ON a.id = ta.artist_id
                LEFT JOIN artist_vibes av ON av.artist_id = a.id
                WHERE {' AND '.join(pe_clauses)} AND {' AND '.join(t_clauses)}
                GROUP BY pe.id
                ORDER BY pe.played_at_utc ASC
                """,
                pe_params,
            )
        ).fetchall()

    # Aggregate per track with behavioral signals
    grouped: dict[int, dict[str, Any]] = {}
    for r in rows:
        tid = int(r["track_id"])
        entry = grouped.get(tid)
        if entry is None:
            genres_list = json.loads(r["genres_json"] or "[]")
            primary_genres_list = (
                json.loads(r["primary_genres_json"]) if r["primary_genres_json"] else []
            )
            moods_list = json.loads(r["moods_json"]) if r["moods_json"] else []
            subgenres_list = json.loads(r["subgenres_json"]) if r["subgenres_json"] else []
            entry = {
                "id": tid,
                "jellyfin_item_id": r["jellyfin_item_id"],
                "jellyfin_album_id": r["jellyfin_album_id"],
                "jellyfin_artist_id": r["jellyfin_artist_id"],
                "musicbrainz_id": r["musicbrainz_id"],
                "artist_musicbrainz_id": r["artist_musicbrainz_id"],
                "title": r["title"],
                "album_name": r["album_name"],
                "artist_id": r["artist_id"],
                "artist_name": r["artist_name"] or "Unknown Artist",
                "all_artist_names": [
                    x.strip().lower() for x in (r["all_artist_names"] or "").split(",") if x.strip()
                ],
                "all_artist_ids": [
                    int(x) for x in (r["all_artist_ids"] or "").split(",") if x.strip().isdigit()
                ],
                "duration_sec": r["duration_sec"],
                "release_year": r["release_year"],
                "genres": genres_list,
                "primary_genres": primary_genres_list,
                "is_orphaned": bool(r["is_orphaned"]),
                "moods": moods_list,
                "subgenres": subgenres_list,
                "energy": round(r["energy"], 2) if r["energy"] is not None else None,
                "valence": round(r["valence"], 2) if r["valence"] is not None else None,
                "confidence": round(r["confidence"], 2) if r["confidence"] is not None else None,
                "grounding_source": r["grounding_source"],
                "vibe_summary": r["vibe_summary"],
                "plays": 0,
                "total_attempts": 0,
                "skip_count": 0,
                "total_sec": 0,
                "completion_sum": 0.0,
                "completion_count": 0,
                "first_played_utc": r["played_at_utc"],
                "last_played_utc": r["played_at_utc"],
                "hour_counts": [0] * 24,
            }
            grouped[tid] = entry

        is_q = bool(r["qualified_flag"])
        dur_played = int(r["play_duration_sec"] or 0)
        entry["total_attempts"] += 1
        if is_q:
            entry["plays"] += 1
            entry["total_sec"] += dur_played
            local_dt = _parse_iso_utc(r["played_at_utc"]).astimezone(tz)
            entry["hour_counts"][local_dt.hour] += 1
            if entry["last_played_utc"] < r["played_at_utc"]:
                entry["last_played_utc"] = r["played_at_utc"]
            if entry["first_played_utc"] > r["played_at_utc"]:
                entry["first_played_utc"] = r["played_at_utc"]
        else:
            entry["skip_count"] += 1

        if entry["duration_sec"] and entry["duration_sec"] > 0:
            ratio = min(1.0, max(0.0, dur_played / entry["duration_sec"]))
            entry["completion_sum"] += ratio
            entry["completion_count"] += 1

    # Normalize filter sets
    q_norm = query.strip().lower() if query and query.strip() else None
    mood_set = _normalize_list(moods)
    sg_set = _normalize_list(subgenres)
    g_set = _normalize_list(genres)
    include_a_names = _normalize_list(artist_names)
    exclude_a_names = _normalize_list(exclude_artists)
    include_a_ids = set(artist_ids or [])
    tod_filter = time_of_day.strip().lower() if time_of_day else None

    filtered: list[dict[str, Any]] = []
    for item in grouped.values():
        total_attempts = item["total_attempts"]
        plays = item["plays"]
        skip_rate = round(item["skip_count"] / total_attempts, 3) if total_attempts else 0.0
        avg_completion = (
            round(item["completion_sum"] / item["completion_count"], 3)
            if item["completion_count"] > 0
            else None
        )
        last_dt = _parse_iso_utc(item["last_played_utc"])
        days_since = max(0, int((now_utc - last_dt).total_seconds() // 86400))
        peak_hour = (
            max(range(24), key=lambda h: item["hour_counts"][h])
            if sum(item["hour_counts"]) > 0
            else None
        )
        tod_affinity = _bucket_time_of_day(peak_hour) if peak_hour is not None else None

        # Apply filters
        if min_plays is not None and plays < min_plays:
            continue
        if max_plays is not None and plays > max_plays:
            continue
        if min_plays is None and plays == 0:
            # Skip purely skipped-only tracks unless explicitly asked (max_plays == 0)
            if max_plays is None:
                continue
        if max_skip_rate is not None and skip_rate > max_skip_rate:
            continue
        if min_completion_ratio is not None:
            if avg_completion is None or avg_completion < min_completion_ratio:
                continue
        if not_played_since_days is not None and days_since < not_played_since_days:
            continue
        if played_within_days is not None and days_since > played_within_days:
            continue
        if tod_filter and tod_affinity != tod_filter:
            continue

        if q_norm:
            hay = f"{item['title']} {item['album_name']} {item['artist_name']}".lower()
            if q_norm not in hay:
                continue
        if include_a_ids and not (set(item["all_artist_ids"]) & include_a_ids):
            continue
        if include_a_names and not any(
            any(target in an for an in item["all_artist_names"]) for target in include_a_names
        ):
            continue
        if exclude_a_names and any(
            any(ex in an for an in item["all_artist_names"]) for ex in exclude_a_names
        ):
            continue

        item_moods_lower = {m.lower() for m in item["moods"]}
        if mood_set:
            if match_mode == "all":
                if not all(m in item_moods_lower for m in mood_set):
                    continue
            else:
                if not any(m in item_moods_lower for m in mood_set):
                    continue

        if sg_set:
            item_sg_lower = [s.lower() for s in item["subgenres"]]
            if not any(any(target in s for s in item_sg_lower) for target in sg_set):
                continue

        if g_set:
            item_g_lower = [g.lower() for g in (item["genres"] + item["primary_genres"])]
            if not any(any(target in g for g in item_g_lower) for target in g_set):
                continue

        if energy_min is not None and (item["energy"] is None or item["energy"] < energy_min):
            continue
        if energy_max is not None and (item["energy"] is None or item["energy"] > energy_max):
            continue
        if valence_min is not None and (item["valence"] is None or item["valence"] < valence_min):
            continue
        if valence_max is not None and (item["valence"] is None or item["valence"] > valence_max):
            continue

        item["skip_rate"] = skip_rate
        item["avg_completion_ratio"] = avg_completion
        item["minutes"] = round(item["total_sec"] / 60, 1)
        item["days_since_last_play"] = days_since
        item["peak_hour"] = peak_hour
        item["time_of_day_affinity"] = tod_affinity
        filtered.append(item)

    # Sort
    reverse = sort_dir.lower() != "asc"
    if sort_by == "random":
        random.shuffle(filtered)
    else:
        key_map = {
            "minutes": lambda x: (x["minutes"], x["plays"]),
            "plays": lambda x: (x["plays"], x["minutes"]),
            "skip_rate": lambda x: (x["skip_rate"], x["total_attempts"]),
            "completion_ratio": lambda x: (
                x["avg_completion_ratio"] if x["avg_completion_ratio"] is not None else -1.0
            ),
            "last_played": lambda x: x["last_played_utc"],
            "first_played": lambda x: x["first_played_utc"],
            "energy": lambda x: x["energy"] if x["energy"] is not None else -1.0,
            "valence": lambda x: x["valence"] if x["valence"] is not None else -1.0,
        }
        filtered.sort(key=key_map.get(sort_by, key_map["plays"]), reverse=reverse)

    total_matches = len(filtered)
    capped_limit = max(1, min(MAX_DISCOVERY_LIMIT, int(limit)))
    safe_offset = max(0, int(offset))
    page = filtered[safe_offset : safe_offset + capped_limit]

    # Optional on-demand Jellyfin ID backfill for returned page
    if resolve_missing and jf_client and page:
        missing_track_ids = [
            p["id"]
            for p in page
            if not p["jellyfin_item_id"] or not p["jellyfin_album_id"] or p["is_orphaned"]
        ]
        missing_artist_ids = list(
            {p["artist_id"] for p in page if p["artist_id"] and not p["jellyfin_artist_id"]}
        )
        if missing_track_ids or missing_artist_ids:
            resolved = await resolve_missing_ids(
                db,
                jf_client,
                artist_ids=missing_artist_ids or None,
                track_ids=missing_track_ids or None,
                max_lookups=25,
            )
            r_artists = {r["artist_id"]: r["jellyfin_artist_id"] for r in resolved["resolved_artists"]}
            r_tracks = {r["track_id"]: r for r in resolved["resolved_tracks"]}
            for p in page:
                if p["artist_id"] in r_artists:
                    p["jellyfin_artist_id"] = r_artists[p["artist_id"]]
                if p["id"] in r_tracks:
                    rt = r_tracks[p["id"]]
                    p["jellyfin_item_id"] = rt["jellyfin_item_id"]
                    p["jellyfin_album_id"] = rt["jellyfin_album_id"] or p["jellyfin_album_id"]
                    p["musicbrainz_id"] = rt["musicbrainz_id"] or p["musicbrainz_id"]
                    p["is_orphaned"] = False

    # Shape response according to detail_level and include flags
    output: list[dict[str, Any]] = []
    compact = detail_level == "compact"
    for p in page:
        rec: dict[str, Any] = {
            "id": p["id"],
            "title": p["title"],
            "artist_id": p["artist_id"],
            "artist_name": p["artist_name"],
            "album_name": p["album_name"],
            "jellyfin_item_id": p["jellyfin_item_id"],
            "jellyfin_album_id": p["jellyfin_album_id"],
            "jellyfin_artist_id": p["jellyfin_artist_id"],
            "musicbrainz_id": p["musicbrainz_id"],
            "plays": p["plays"],
            "minutes": p["minutes"],
        }
        if not compact:
            rec.update(
                {
                    "artist_musicbrainz_id": p["artist_musicbrainz_id"],
                    "duration_sec": p["duration_sec"],
                    "release_year": p["release_year"],
                    "genres": p["genres"],
                    "is_orphaned": p["is_orphaned"],
                }
            )
        if include_behavior:
            rec["behavior"] = {
                "total_attempts": p["total_attempts"],
                "skip_count": p["skip_count"],
                "skip_rate": p["skip_rate"],
                "avg_completion_ratio": p["avg_completion_ratio"],
                "first_played_utc": p["first_played_utc"],
                "last_played_utc": p["last_played_utc"],
                "days_since_last_play": p["days_since_last_play"],
                "peak_hour": p["peak_hour"],
                "time_of_day_affinity": p["time_of_day_affinity"],
            }
        if include_vibes:
            vibe_obj: dict[str, Any] = {
                "primary_genres": p["primary_genres"],
                "moods": p["moods"],
                "subgenres": p["subgenres"],
                "energy": p["energy"],
                "valence": p["valence"],
            }
            if not compact:
                vibe_obj["confidence"] = p["confidence"]
                vibe_obj["grounding_source"] = p["grounding_source"]
                vibe_obj["vibe_summary"] = p["vibe_summary"]
            rec["vibes"] = vibe_obj
        output.append(rec)

    return {
        "total_matches": total_matches,
        "offset": safe_offset,
        "limit": capped_limit,
        "tracks": output,
    }


async def get_recent_plays(
    db: Database,
    user_id: str,
    tz_name: str,
    *,
    limit: int = 25,
    offset: int = 0,
    include_skipped: bool = True,
    range_key: str = "all",
    start: str | None = None,
    end: str | None = None,
) -> dict[str, Any]:
    """Return recent play events with Jellyfin IDs and completion ratios."""
    tz = ZoneInfo(tz_name)
    start_utc, end_utc = resolve_date_range(range_key, tz_name, start, end)
    capped_limit = max(1, min(MAX_DISCOVERY_LIMIT, int(limit)))
    safe_offset = max(0, int(offset))

    clauses = ["pe.user_id = ?"]
    params: list[Any] = [user_id]
    if not include_skipped:
        clauses.append("pe.is_qualified = 1")
    if start_utc:
        clauses.append("pe.played_at_utc >= ?")
        params.append(start_utc)
    if end_utc:
        clauses.append("pe.played_at_utc <= ?")
        params.append(end_utc)

    async with db.connect() as conn:
        rows = await (
            await conn.execute(
                f"""
                SELECT
                    pe.id AS play_id,
                    pe.played_at_utc,
                    pe.play_duration_sec,
                    pe.is_qualified,
                    pe.client_name,
                    pe.device_name,
                    pe.source,
                    t.id AS track_id,
                    t.jellyfin_item_id,
                    t.jellyfin_album_id,
                    t.musicbrainz_id,
                    t.title,
                    t.album_name,
                    t.duration_sec,
                    COALESCE(MIN(a.id), NULL) AS artist_id,
                    COALESCE(MIN(a.name), 'Unknown Artist') AS artist_name,
                    COALESCE(MIN(a.jellyfin_artist_id), NULL) AS jellyfin_artist_id
                FROM play_events pe
                JOIN tracks t ON t.id = pe.track_id
                LEFT JOIN track_artists ta ON ta.track_id = t.id AND ta.role = 'artist'
                LEFT JOIN artists a ON a.id = ta.artist_id
                WHERE {' AND '.join(clauses)}
                GROUP BY pe.id
                ORDER BY pe.played_at_utc DESC, pe.id DESC
                LIMIT ? OFFSET ?
                """,
                [*params, capped_limit, safe_offset],
            )
        ).fetchall()

    plays: list[dict[str, Any]] = []
    for r in rows:
        local_dt = _parse_iso_utc(r["played_at_utc"]).astimezone(tz)
        dur_sec = r["duration_sec"]
        completion = (
            round(min(1.0, max(0.0, int(r["play_duration_sec"] or 0) / dur_sec)), 3)
            if dur_sec and dur_sec > 0
            else None
        )
        plays.append(
            {
                "play_id": r["play_id"],
                "played_at_utc": r["played_at_utc"],
                "played_at_local": local_dt.isoformat(),
                "play_duration_sec": r["play_duration_sec"],
                "duration_sec": dur_sec,
                "completion_ratio": completion,
                "is_qualified": bool(r["is_qualified"]),
                "client_name": r["client_name"],
                "device_name": r["device_name"],
                "source": r["source"],
                "track_id": r["track_id"],
                "title": r["title"],
                "album_name": r["album_name"],
                "artist_id": r["artist_id"],
                "artist_name": r["artist_name"],
                "jellyfin_item_id": r["jellyfin_item_id"],
                "jellyfin_album_id": r["jellyfin_album_id"],
                "jellyfin_artist_id": r["jellyfin_artist_id"],
                "musicbrainz_id": r["musicbrainz_id"],
            }
        )

    return {"offset": safe_offset, "limit": capped_limit, "plays": plays}


async def fetch_lyrics_batch(
    db: Database,
    jf_client: JellyfinClient,
    track_ids: list[int],
    max_lines_per_track: int = 20,
) -> dict[str, Any]:
    """Fetch lyrics lines for up to MAX_LYRIC_TRACKS tracks from Jellyfin."""
    unique_ids = list(dict.fromkeys(int(tid) for tid in track_ids))[:MAX_LYRIC_TRACKS]
    if not unique_ids:
        return {"tracks": [], "capped_at": MAX_LYRIC_TRACKS}

    placeholders = ",".join("?" for _ in unique_ids)
    async with db.connect() as conn:
        rows = await (
            await conn.execute(
                f"""
                SELECT t.id, t.jellyfin_item_id, t.title,
                       COALESCE(MIN(a.name), 'Unknown Artist') AS artist_name
                FROM tracks t
                LEFT JOIN track_artists ta ON ta.track_id = t.id AND ta.role = 'artist'
                LEFT JOIN artists a ON a.id = ta.artist_id
                WHERE t.id IN ({placeholders})
                GROUP BY t.id
                """,
                unique_ids,
            )
        ).fetchall()

    row_map = {int(r["id"]): r for r in rows}
    line_cap = max(1, min(100, int(max_lines_per_track)))
    results: list[dict[str, Any]] = []
    for tid in unique_ids:
        row = row_map.get(tid)
        if not row:
            results.append({"track_id": tid, "found": False, "lines": []})
            continue
        jf_id = row["jellyfin_item_id"]
        lines = await jf_client.fetch_track_lyrics(jf_id) if jf_id else None
        results.append(
            {
                "track_id": tid,
                "jellyfin_item_id": jf_id,
                "title": row["title"],
                "artist_name": row["artist_name"],
                "found": bool(lines),
                "lines": lines[:line_cap] if lines else [],
            }
        )

    return {"tracks": results, "capped_at": MAX_LYRIC_TRACKS}
