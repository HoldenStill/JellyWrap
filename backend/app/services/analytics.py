"""Deterministic SQL analytics engine scoped strictly to session user_id."""

import json
from datetime import date, datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from app.db import Database


def resolve_date_range(
    range_key: str,
    tz_name: str,
    start: str | None = None,
    end: str | None = None,
) -> tuple[str | None, str | None]:
    """Resolve range_key (7d, 30d, 6m, ytd, all, custom) to UTC ISO bounds."""
    tz = ZoneInfo(tz_name)
    now_local = datetime.now(tz)

    if range_key == "all":
        return None, None
    if range_key == "custom" and start and end:
        s_dt = datetime.fromisoformat(start).replace(
            hour=0, minute=0, second=0, tzinfo=tz
        )
        e_dt = datetime.fromisoformat(end).replace(
            hour=23, minute=59, second=59, tzinfo=tz
        )
        return (
            s_dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            e_dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        )

    days_map = {"7d": 7, "30d": 30, "6m": 182}
    if range_key in days_map:
        s_dt = (now_local - timedelta(days=days_map[range_key])).replace(
            hour=0, minute=0, second=0
        )
    elif range_key == "ytd":
        s_dt = now_local.replace(month=1, day=1, hour=0, minute=0, second=0)
    else:
        s_dt = (now_local - timedelta(days=30)).replace(hour=0, minute=0, second=0)

    return (
        s_dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        now_local.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    )


def _time_clause(
    start_utc: str | None,
    end_utc: str | None,
    *,
    include_skipped: bool = False,
    min_play_sec: int | None = None,
    include_orphaned: bool = True,
) -> tuple[str, list[Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if min_play_sec is not None:
        clauses.append("pe.play_duration_sec >= ?")
        params.append(int(min_play_sec))
    elif not include_skipped:
        clauses.append("pe.is_qualified = 1")
    if not include_orphaned:
        clauses.append(
            "EXISTS (SELECT 1 FROM tracks tx WHERE tx.id = pe.track_id AND tx.is_orphaned = 0)"
        )
    if start_utc:
        clauses.append("pe.played_at_utc >= ?")
        params.append(start_utc)
    if end_utc:
        clauses.append("pe.played_at_utc <= ?")
        params.append(end_utc)
    return (" AND ".join(clauses) if clauses else "1=1"), params


def _compute_streaks(local_dates: list[date]) -> tuple[int, int]:
    """Return (longest_streak, current_streak) from sorted unique local dates."""
    if not local_dates:
        return 0, 0
    longest = 1
    run = 1
    for i in range(1, len(local_dates)):
        if (local_dates[i] - local_dates[i - 1]).days == 1:
            run += 1
            if run > longest:
                longest = run
        else:
            run = 1
    current = run
    return longest, current


async def get_overview(
    db: Database,
    user_id: str,
    tz_name: str,
    start_utc: str | None,
    end_utc: str | None,
    *,
    min_play_sec: int | None = None,
) -> dict[str, Any]:
    """Compute KPI strip metrics for the user and date range."""
    where_sql, time_params = _time_clause(start_utc, end_utc, min_play_sec=min_play_sec)
    tz = ZoneInfo(tz_name)

    async with db.connect() as conn:
        kpi_row = await (
            await conn.execute(
                f"""
                SELECT
                    COUNT(*) AS total_plays,
                    COALESCE(SUM(pe.play_duration_sec), 0) AS total_sec,
                    COUNT(DISTINCT pe.track_id) AS unique_tracks,
                    COUNT(DISTINCT ta.artist_id) AS unique_artists
                FROM play_events pe
                LEFT JOIN track_artists ta ON ta.track_id = pe.track_id AND ta.role = 'artist'
                WHERE pe.user_id = ? AND {where_sql}
                """,
                [user_id, *time_params],
            )
        ).fetchone()

        ts_rows = await (
            await conn.execute(
                f"""
                SELECT pe.played_at_utc
                FROM play_events pe
                WHERE pe.user_id = ? AND {where_sql}
                ORDER BY pe.played_at_utc ASC
                """,
                [user_id, *time_params],
            )
        ).fetchall()

        # Discovery rate: artists in range whose first-ever play for this user is in range
        disc_row = await (
            await conn.execute(
                f"""
                WITH first_seen AS (
                    SELECT ta.artist_id, MIN(pe.played_at_utc) AS first_play
                    FROM play_events pe
                    JOIN track_artists ta ON ta.track_id = pe.track_id AND ta.role = 'artist'
                    WHERE pe.user_id = ? AND pe.is_qualified = 1
                    GROUP BY ta.artist_id
                ),
                in_range AS (
                    SELECT DISTINCT ta.artist_id
                    FROM play_events pe
                    JOIN track_artists ta ON ta.track_id = pe.track_id AND ta.role = 'artist'
                    WHERE pe.user_id = ? AND {where_sql}
                )
                SELECT
                    COUNT(*) AS total_artists,
                    SUM(CASE WHEN (? IS NULL OR fs.first_play >= ?) THEN 1 ELSE 0 END) AS new_artists
                FROM in_range ir
                JOIN first_seen fs ON fs.artist_id = ir.artist_id
                """,
                [user_id, user_id, *time_params, start_utc, start_utc],
            )
        ).fetchone()

    local_dates = sorted(
        {
            datetime.fromisoformat(r["played_at_utc"].replace("Z", "+00:00"))
            .astimezone(tz)
            .date()
            for r in ts_rows
        }
    )
    longest_streak, current_streak = _compute_streaks(local_dates)
    total_artists = int(disc_row["total_artists"] or 0)
    new_artists = int(disc_row["new_artists"] or 0)
    discovery_rate = round((new_artists / total_artists) * 100, 1) if total_artists else 0.0

    return {
        "total_plays": int(kpi_row["total_plays"] or 0),
        "total_minutes": round(int(kpi_row["total_sec"] or 0) / 60, 1),
        "unique_tracks": int(kpi_row["unique_tracks"] or 0),
        "unique_artists": int(kpi_row["unique_artists"] or 0),
        "active_days": len(local_dates),
        "longest_streak": longest_streak,
        "current_streak": current_streak,
        "discovery_rate": discovery_rate,
        "new_artists": new_artists,
    }


async def get_top_items(
    db: Database,
    user_id: str,
    kind: str,
    sort_by: str,
    limit: int,
    start_utc: str | None,
    end_utc: str | None,
    *,
    offset: int = 0,
    min_play_sec: int | None = None,
    include_orphaned: bool = True,
) -> list[dict[str, Any]]:
    """Return top artists, albums, or tracks sorted by minutes or plays."""
    where_sql, time_params = _time_clause(
        start_utc, end_utc, min_play_sec=min_play_sec, include_orphaned=include_orphaned
    )
    order_col = "total_sec DESC, plays DESC" if sort_by == "minutes" else "plays DESC, total_sec DESC"
    safe_offset = max(0, int(offset))

    async with db.connect() as conn:
        if kind == "artists":
            rows = await (
                await conn.execute(
                    f"""
                    WITH album_totals AS (
                        SELECT
                            ta.artist_id,
                            t.art_cache_key,
                            SUM(pe.play_duration_sec) AS album_sec
                        FROM play_events pe
                        JOIN tracks t ON t.id = pe.track_id
                        JOIN track_artists ta ON ta.track_id = t.id AND ta.role = 'artist'
                        WHERE pe.user_id = ? AND {where_sql}
                          AND t.art_cache_key IS NOT NULL AND t.art_cache_key != ''
                        GROUP BY ta.artist_id, t.album_name, t.art_cache_key
                    ),
                    best_album AS (
                        SELECT artist_id, art_cache_key
                        FROM (
                            SELECT
                                artist_id,
                                art_cache_key,
                                ROW_NUMBER() OVER (
                                    PARTITION BY artist_id
                                    ORDER BY album_sec DESC
                                ) AS rn
                            FROM album_totals
                        )
                        WHERE rn = 1
                    )
                    SELECT
                        a.id, a.name, a.jellyfin_artist_id, a.musicbrainz_id,
                        COALESCE(a.art_cache_key, ba.art_cache_key) AS art_cache_key,
                        COUNT(*) AS plays,
                        COALESCE(SUM(pe.play_duration_sec), 0) AS total_sec,
                        av.primary_genres_json, av.moods_json, av.energy, av.valence,
                        av.confidence, av.grounding_source, av.vibe_summary
                    FROM play_events pe
                    JOIN track_artists ta ON ta.track_id = pe.track_id AND ta.role = 'artist'
                    JOIN artists a ON a.id = ta.artist_id
                    LEFT JOIN best_album ba ON ba.artist_id = a.id
                    LEFT JOIN artist_vibes av ON av.artist_id = a.id
                    WHERE pe.user_id = ? AND {where_sql}
                    GROUP BY a.id
                    ORDER BY {order_col}
                    LIMIT ? OFFSET ?
                    """,
                    [user_id, *time_params, user_id, *time_params, limit, safe_offset],
                )
            ).fetchall()
            return [
                {
                    "id": r["id"],
                    "name": r["name"],
                    "jellyfin_artist_id": r["jellyfin_artist_id"],
                    "musicbrainz_id": r["musicbrainz_id"],
                    "art_cache_key": r["art_cache_key"],
                    "plays": r["plays"],
                    "minutes": round(r["total_sec"] / 60, 1),
                    "primary_genres": (
                        json.loads(r["primary_genres_json"]) if r["primary_genres_json"] else []
                    ),
                    "moods": json.loads(r["moods_json"]) if r["moods_json"] else [],
                    "energy": r["energy"],
                    "valence": r["valence"],
                    "confidence": r["confidence"],
                    "grounding_source": r["grounding_source"],
                    "vibe_summary": r["vibe_summary"],
                }
                for r in rows
            ]

        if kind == "albums":
            rows = await (
                await conn.execute(
                    f"""
                    SELECT
                        t.album_name,
                        COALESCE(MIN(a.name), 'Unknown Artist') AS artist_name,
                        MIN(a.id) AS artist_id,
                        MIN(a.jellyfin_artist_id) AS jellyfin_artist_id,
                        MIN(t.jellyfin_album_id) AS jellyfin_album_id,
                        MIN(t.art_cache_key) AS art_cache_key,
                        COUNT(*) AS plays,
                        COALESCE(SUM(pe.play_duration_sec), 0) AS total_sec
                    FROM play_events pe
                    JOIN tracks t ON t.id = pe.track_id
                    LEFT JOIN track_artists ta ON ta.track_id = t.id AND ta.role = 'artist'
                    LEFT JOIN artists a ON a.id = ta.artist_id
                    WHERE pe.user_id = ? AND t.album_name != '' AND {where_sql}
                    GROUP BY t.album_name
                    ORDER BY {order_col}
                    LIMIT ? OFFSET ?
                    """,
                    [user_id, *time_params, limit, safe_offset],
                )
            ).fetchall()
            return [
                {
                    "album_name": r["album_name"],
                    "artist_name": r["artist_name"],
                    "artist_id": r["artist_id"],
                    "jellyfin_artist_id": r["jellyfin_artist_id"],
                    "jellyfin_album_id": r["jellyfin_album_id"],
                    "art_cache_key": r["art_cache_key"],
                    "plays": r["plays"],
                    "minutes": round(r["total_sec"] / 60, 1),
                }
                for r in rows
            ]

        # tracks
        rows = await (
            await conn.execute(
                f"""
                SELECT
                    t.id, t.jellyfin_item_id, t.jellyfin_album_id, t.musicbrainz_id,
                    t.title, t.album_name, t.art_cache_key, t.is_orphaned,
                    COALESCE(MIN(a.name), 'Unknown Artist') AS artist_name,
                    MIN(a.id) AS artist_id,
                    MIN(a.jellyfin_artist_id) AS jellyfin_artist_id,
                    COUNT(*) AS plays,
                    COALESCE(SUM(pe.play_duration_sec), 0) AS total_sec
                FROM play_events pe
                JOIN tracks t ON t.id = pe.track_id
                LEFT JOIN track_artists ta ON ta.track_id = t.id AND ta.role = 'artist'
                LEFT JOIN artists a ON a.id = ta.artist_id
                WHERE pe.user_id = ? AND {where_sql}
                GROUP BY t.id
                ORDER BY {order_col}
                LIMIT ? OFFSET ?
                """,
                [user_id, *time_params, limit, safe_offset],
            )
        ).fetchall()
        return [
            {
                "id": r["id"],
                "jellyfin_item_id": r["jellyfin_item_id"],
                "jellyfin_album_id": r["jellyfin_album_id"],
                "jellyfin_artist_id": r["jellyfin_artist_id"],
                "musicbrainz_id": r["musicbrainz_id"],
                "title": r["title"],
                "album_name": r["album_name"],
                "artist_name": r["artist_name"],
                "artist_id": r["artist_id"],
                "art_cache_key": r["art_cache_key"],
                "is_orphaned": bool(r["is_orphaned"]),
                "plays": r["plays"],
                "minutes": round(r["total_sec"] / 60, 1),
            }
            for r in rows
        ]


async def get_artist_detail(
    db: Database, user_id: str, artist_id: int, tz_name: str
) -> dict[str, Any] | None:
    """Return drill-down stats, top tracks, vibes, and play timeline for an artist."""
    tz = ZoneInfo(tz_name)
    async with db.connect() as conn:
        artist = await (
            await conn.execute(
                """
                SELECT a.id, a.name, a.jellyfin_artist_id, a.musicbrainz_id,
                       COALESCE(
                           a.art_cache_key,
                           (
                               SELECT t.art_cache_key
                               FROM play_events pe
                               JOIN tracks t ON t.id = pe.track_id
                               JOIN track_artists ta ON ta.track_id = t.id AND ta.role = 'artist'
                               WHERE pe.user_id = ? AND ta.artist_id = a.id AND pe.is_qualified = 1
                                 AND t.art_cache_key IS NOT NULL AND t.art_cache_key != ''
                               GROUP BY t.album_name, t.art_cache_key
                               ORDER BY SUM(pe.play_duration_sec) DESC
                               LIMIT 1
                           )
                       ) AS art_cache_key,
                       av.primary_genres_json, av.moods_json, av.subgenres_json,
                       av.energy, av.valence, av.confidence, av.grounding_source, av.vibe_summary
                FROM artists a
                LEFT JOIN artist_vibes av ON av.artist_id = a.id
                WHERE a.id = ?
                """,
                (user_id, artist_id),
            )
        ).fetchone()
        if not artist:
            return None

        tracks = await (
            await conn.execute(
                """
                SELECT t.id, t.jellyfin_item_id, t.jellyfin_album_id, t.musicbrainz_id,
                       t.title, t.album_name, COUNT(*) AS plays,
                       COALESCE(SUM(pe.play_duration_sec), 0) AS total_sec
                FROM play_events pe
                JOIN tracks t ON t.id = pe.track_id
                JOIN track_artists ta ON ta.track_id = t.id AND ta.role = 'artist'
                WHERE pe.user_id = ? AND ta.artist_id = ? AND pe.is_qualified = 1
                GROUP BY t.id
                ORDER BY plays DESC, total_sec DESC
                LIMIT 20
                """,
                (user_id, artist_id),
            )
        ).fetchall()

        events = await (
            await conn.execute(
                """
                SELECT pe.played_at_utc, pe.play_duration_sec
                FROM play_events pe
                JOIN track_artists ta ON ta.track_id = pe.track_id AND ta.role = 'artist'
                WHERE pe.user_id = ? AND ta.artist_id = ? AND pe.is_qualified = 1
                ORDER BY pe.played_at_utc ASC
                """,
                (user_id, artist_id),
            )
        ).fetchall()

    timeline: dict[str, dict[str, Any]] = {}
    for ev in events:
        d = (
            datetime.fromisoformat(ev["played_at_utc"].replace("Z", "+00:00"))
            .astimezone(tz)
            .strftime("%Y-%m-%d")
        )
        if d not in timeline:
            timeline[d] = {"date": d, "plays": 0, "minutes": 0.0}
        timeline[d]["plays"] += 1
        timeline[d]["minutes"] = round(
            timeline[d]["minutes"] + ev["play_duration_sec"] / 60, 1
        )

    return {
        "id": artist["id"],
        "name": artist["name"],
        "jellyfin_artist_id": artist["jellyfin_artist_id"],
        "musicbrainz_id": artist["musicbrainz_id"],
        "art_cache_key": artist["art_cache_key"],
        "primary_genres": (
            json.loads(artist["primary_genres_json"]) if artist["primary_genres_json"] else []
        ),
        "moods": json.loads(artist["moods_json"]) if artist["moods_json"] else [],
        "subgenres": json.loads(artist["subgenres_json"]) if artist["subgenres_json"] else [],
        "energy": artist["energy"],
        "valence": artist["valence"],
        "confidence": artist["confidence"],
        "grounding_source": artist["grounding_source"],
        "vibe_summary": artist["vibe_summary"],
        "first_played_utc": events[0]["played_at_utc"] if events else None,
        "total_plays": len(events),
        "total_minutes": round(sum(e["play_duration_sec"] for e in events) / 60, 1),
        "top_tracks": [
            {
                "id": t["id"],
                "jellyfin_item_id": t["jellyfin_item_id"],
                "jellyfin_album_id": t["jellyfin_album_id"],
                "musicbrainz_id": t["musicbrainz_id"],
                "title": t["title"],
                "album_name": t["album_name"],
                "plays": t["plays"],
                "minutes": round(t["total_sec"] / 60, 1),
            }
            for t in tracks
        ],
        "timeline": list(timeline.values()),
    }


async def get_album_detail(
    db: Database,
    user_id: str,
    album_name: str,
    tz_name: str,
    artist_id: int | None = None,
    include_timeline: bool = True,
) -> dict[str, Any] | None:
    """Return drill-down stats, tracks with Jellyfin IDs, and optional timeline for an album."""
    tz = ZoneInfo(tz_name)
    params: list[Any] = [user_id, album_name]
    artist_filter = ""
    if artist_id is not None:
        artist_filter = "AND ta.artist_id = ?"
        params.append(artist_id)

    async with db.connect() as conn:
        tracks = await (
            await conn.execute(
                f"""
                SELECT
                    t.id, t.jellyfin_item_id, t.jellyfin_album_id, t.musicbrainz_id,
                    t.title, t.duration_sec, t.release_year, t.genres_json, t.art_cache_key,
                    COALESCE(MIN(a.name), 'Unknown Artist') AS artist_name,
                    MIN(a.id) AS artist_id,
                    MIN(a.jellyfin_artist_id) AS jellyfin_artist_id,
                    COUNT(pe.id) AS plays,
                    COALESCE(SUM(pe.play_duration_sec), 0) AS total_sec
                FROM tracks t
                JOIN play_events pe ON pe.track_id = t.id AND pe.user_id = ? AND pe.is_qualified = 1
                LEFT JOIN track_artists ta ON ta.track_id = t.id AND ta.role = 'artist'
                LEFT JOIN artists a ON a.id = ta.artist_id
                WHERE t.album_name = ? {artist_filter}
                GROUP BY t.id
                ORDER BY plays DESC, total_sec DESC
                """,
                params,
            )
        ).fetchall()

        if not tracks:
            return None

        timeline_rows = []
        if include_timeline:
            timeline_rows = await (
                await conn.execute(
                    f"""
                    SELECT pe.played_at_utc, pe.play_duration_sec
                    FROM play_events pe
                    JOIN tracks t ON t.id = pe.track_id
                    LEFT JOIN track_artists ta ON ta.track_id = t.id AND ta.role = 'artist'
                    WHERE pe.user_id = ? AND t.album_name = ? AND pe.is_qualified = 1 {artist_filter}
                    ORDER BY pe.played_at_utc ASC
                    """,
                    params,
                )
            ).fetchall()

    timeline: dict[str, dict[str, Any]] = {}
    for ev in timeline_rows:
        d = (
            datetime.fromisoformat(ev["played_at_utc"].replace("Z", "+00:00"))
            .astimezone(tz)
            .strftime("%Y-%m-%d")
        )
        if d not in timeline:
            timeline[d] = {"date": d, "plays": 0, "minutes": 0.0}
        timeline[d]["plays"] += 1
        timeline[d]["minutes"] = round(
            timeline[d]["minutes"] + ev["play_duration_sec"] / 60, 1
        )

    first = tracks[0]
    total_plays = sum(int(t["plays"]) for t in tracks)
    total_sec = sum(int(t["total_sec"]) for t in tracks)
    return {
        "album_name": album_name,
        "artist_name": first["artist_name"],
        "artist_id": first["artist_id"],
        "jellyfin_artist_id": first["jellyfin_artist_id"],
        "jellyfin_album_id": next((t["jellyfin_album_id"] for t in tracks if t["jellyfin_album_id"]), None),
        "art_cache_key": next((t["art_cache_key"] for t in tracks if t["art_cache_key"]), None),
        "release_year": next((t["release_year"] for t in tracks if t["release_year"]), None),
        "total_plays": total_plays,
        "total_minutes": round(total_sec / 60, 1),
        "tracks": [
            {
                "id": t["id"],
                "jellyfin_item_id": t["jellyfin_item_id"],
                "jellyfin_album_id": t["jellyfin_album_id"],
                "musicbrainz_id": t["musicbrainz_id"],
                "title": t["title"],
                "duration_sec": t["duration_sec"],
                "plays": t["plays"],
                "minutes": round(t["total_sec"] / 60, 1),
            }
            for t in tracks
        ],
        "timeline": list(timeline.values()) if include_timeline else [],
    }


async def get_heatmap(
    db: Database,
    user_id: str,
    tz_name: str,
    start_utc: str | None,
    end_utc: str | None,
) -> list[list[int]]:
    """Return 7x24 matrix (Mon=0..Sun=6 x hour 0..23) in user's timezone."""
    where_sql, time_params = _time_clause(start_utc, end_utc)
    tz = ZoneInfo(tz_name)
    matrix = [[0 for _ in range(24)] for _ in range(7)]

    async with db.connect() as conn:
        rows = await (
            await conn.execute(
                f"""
                SELECT pe.played_at_utc
                FROM play_events pe
                WHERE pe.user_id = ? AND {where_sql}
                """,
                [user_id, *time_params],
            )
        ).fetchall()

    for r in rows:
        dt = datetime.fromisoformat(
            r["played_at_utc"].replace("Z", "+00:00")
        ).astimezone(tz)
        matrix[dt.weekday()][dt.hour] += 1

    return matrix


async def get_vibe_evolution(
    db: Database,
    user_id: str,
    tz_name: str,
    start_utc: str | None,
    end_utc: str | None,
) -> dict[str, Any]:
    """Return mood distribution and monthly energy/valence trajectory."""
    where_sql, time_params = _time_clause(start_utc, end_utc)
    tz = ZoneInfo(tz_name)

    async with db.connect() as conn:
        rows = await (
            await conn.execute(
                f"""
                SELECT pe.played_at_utc, av.moods_json, av.energy, av.valence
                FROM play_events pe
                JOIN track_artists ta ON ta.track_id = pe.track_id AND ta.role = 'artist'
                JOIN artist_vibes av ON av.artist_id = ta.artist_id
                WHERE pe.user_id = ? AND {where_sql}
                ORDER BY pe.played_at_utc ASC
                """,
                [user_id, *time_params],
            )
        ).fetchall()

    mood_counts: dict[str, int] = {}
    monthly: dict[str, dict[str, Any]] = {}
    for r in rows:
        moods = json.loads(r["moods_json"]) if r["moods_json"] else []
        for m in moods:
            mood_counts[m] = mood_counts.get(m, 0) + 1
        month_key = (
            datetime.fromisoformat(r["played_at_utc"].replace("Z", "+00:00"))
            .astimezone(tz)
            .strftime("%Y-%m")
        )
        if month_key not in monthly:
            monthly[month_key] = {"month": month_key, "energy_sum": 0, "valence_sum": 0, "count": 0}
        monthly[month_key]["energy_sum"] += r["energy"]
        monthly[month_key]["valence_sum"] += r["valence"]
        monthly[month_key]["count"] += 1

    trajectory = [
        {
            "month": m["month"],
            "energy": round(m["energy_sum"] / m["count"], 2),
            "valence": round(m["valence_sum"] / m["count"], 2),
        }
        for m in monthly.values()
    ]
    top_moods = [
        {"mood": k, "count": v}
        for k, v in sorted(mood_counts.items(), key=lambda kv: kv[1], reverse=True)
    ]
    return {"moods": top_moods, "trajectory": trajectory}


async def get_devices(
    db: Database, user_id: str, start_utc: str | None, end_utc: str | None
) -> list[dict[str, Any]]:
    """Return client & device breakdown."""
    where_sql, time_params = _time_clause(start_utc, end_utc)
    async with db.connect() as conn:
        rows = await (
            await conn.execute(
                f"""
                SELECT
                    COALESCE(NULLIF(pe.client_name, ''), 'Unknown') AS client_name,
                    COALESCE(NULLIF(pe.device_name, ''), 'Unknown') AS device_name,
                    COUNT(*) AS plays,
                    COALESCE(SUM(pe.play_duration_sec), 0) AS total_sec
                FROM play_events pe
                WHERE pe.user_id = ? AND {where_sql}
                GROUP BY client_name, device_name
                ORDER BY plays DESC
                """,
                [user_id, *time_params],
            )
        ).fetchall()
    return [
        {
            "client_name": r["client_name"],
            "device_name": r["device_name"],
            "plays": r["plays"],
            "minutes": round(r["total_sec"] / 60, 1),
        }
        for r in rows
    ]


async def get_binges(
    db: Database, user_id: str, start_utc: str | None, end_utc: str | None
) -> list[dict[str, Any]]:
    """Detect top binge listening sessions (consecutive plays <= 15m apart)."""
    where_sql, time_params = _time_clause(start_utc, end_utc)
    async with db.connect() as conn:
        rows = await (
            await conn.execute(
                f"""
                SELECT pe.played_at_utc, pe.play_duration_sec
                FROM play_events pe
                WHERE pe.user_id = ? AND {where_sql}
                ORDER BY pe.played_at_utc ASC
                """,
                [user_id, *time_params],
            )
        ).fetchall()

    if not rows:
        return []

    sessions: list[dict[str, Any]] = []
    cur_start = datetime.fromisoformat(rows[0]["played_at_utc"].replace("Z", "+00:00"))
    cur_end = cur_start
    cur_plays = 1
    cur_sec = rows[0]["play_duration_sec"]

    for r in rows[1:]:
        dt = datetime.fromisoformat(r["played_at_utc"].replace("Z", "+00:00"))
        if (dt - cur_end).total_seconds() <= 900:
            cur_end = dt
            cur_plays += 1
            cur_sec += r["play_duration_sec"]
        else:
            sessions.append(
                {
                    "start_utc": cur_start.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "end_utc": cur_end.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "plays": cur_plays,
                    "minutes": round(cur_sec / 60, 1),
                }
            )
            cur_start = dt
            cur_end = dt
            cur_plays = 1
            cur_sec = r["play_duration_sec"]

    sessions.append(
        {
            "start_utc": cur_start.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "end_utc": cur_end.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "plays": cur_plays,
            "minutes": round(cur_sec / 60, 1),
        }
    )
    sessions.sort(key=lambda s: (s["plays"], s["minutes"]), reverse=True)
    return sessions[:5]


async def get_biggest_day(
    db: Database,
    user_id: str,
    tz_name: str,
    start_utc: str | None,
    end_utc: str | None,
) -> dict[str, Any] | None:
    """Return the single local calendar day with the highest listening minutes."""
    where_sql, time_params = _time_clause(start_utc, end_utc)
    tz = ZoneInfo(tz_name)
    async with db.connect() as conn:
        rows = await (
            await conn.execute(
                f"""
                SELECT pe.played_at_utc, pe.play_duration_sec
                FROM play_events pe
                WHERE pe.user_id = ? AND {where_sql}
                """,
                [user_id, *time_params],
            )
        ).fetchall()

    if not rows:
        return None

    daily: dict[str, dict[str, Any]] = {}
    for r in rows:
        d = (
            datetime.fromisoformat(r["played_at_utc"].replace("Z", "+00:00"))
            .astimezone(tz)
            .strftime("%Y-%m-%d")
        )
        if d not in daily:
            daily[d] = {"date": d, "sec": 0, "plays": 0}
        daily[d]["sec"] += int(r["play_duration_sec"] or 0)
        daily[d]["plays"] += 1

    best = max(daily.values(), key=lambda x: (x["sec"], x["plays"]))
    return {
        "date": best["date"],
        "minutes": round(best["sec"] / 60, 1),
        "plays": best["plays"],
    }


async def get_monthly_timeline(
    db: Database,
    user_id: str,
    tz_name: str,
    start_utc: str | None,
    end_utc: str | None,
) -> list[dict[str, Any]]:
    """Return chronological monthly listening totals with each month's top artist."""
    where_sql, time_params = _time_clause(start_utc, end_utc)
    tz = ZoneInfo(tz_name)
    async with db.connect() as conn:
        rows = await (
            await conn.execute(
                f"""
                SELECT pe.played_at_utc, pe.play_duration_sec, a.name AS artist_name
                FROM play_events pe
                LEFT JOIN track_artists ta ON ta.track_id = pe.track_id AND ta.role = 'artist'
                LEFT JOIN artists a ON a.id = ta.artist_id
                WHERE pe.user_id = ? AND {where_sql}
                ORDER BY pe.played_at_utc ASC
                """,
                [user_id, *time_params],
            )
        ).fetchall()

    months: dict[str, dict[str, Any]] = {}
    for r in rows:
        m_key = (
            datetime.fromisoformat(r["played_at_utc"].replace("Z", "+00:00"))
            .astimezone(tz)
            .strftime("%Y-%m")
        )
        if m_key not in months:
            months[m_key] = {"month": m_key, "sec": 0, "plays": 0, "artists": {}}
        months[m_key]["sec"] += int(r["play_duration_sec"] or 0)
        months[m_key]["plays"] += 1
        if r["artist_name"]:
            months[m_key]["artists"][r["artist_name"]] = (
                months[m_key]["artists"].get(r["artist_name"], 0)
                + int(r["play_duration_sec"] or 0)
            )

    result: list[dict[str, Any]] = []
    for m_key in sorted(months.keys()):
        entry = months[m_key]
        top_artist = (
            max(entry["artists"].items(), key=lambda kv: kv[1])[0]
            if entry["artists"]
            else None
        )
        result.append(
            {
                "month": m_key,
                "minutes": round(entry["sec"] / 60, 1),
                "plays": entry["plays"],
                "top_artist": top_artist,
            }
        )
    return result


async def get_top_subgenres(
    db: Database,
    user_id: str,
    start_utc: str | None,
    end_utc: str | None,
    limit: int = 8,
) -> list[dict[str, Any]]:
    """Aggregate top subgenres from artist_vibes for the user's played artists."""
    where_sql, time_params = _time_clause(start_utc, end_utc)
    async with db.connect() as conn:
        rows = await (
            await conn.execute(
                f"""
                SELECT av.subgenres_json
                FROM play_events pe
                JOIN track_artists ta ON ta.track_id = pe.track_id AND ta.role = 'artist'
                JOIN artist_vibes av ON av.artist_id = ta.artist_id
                WHERE pe.user_id = ? AND {where_sql}
                """,
                [user_id, *time_params],
            )
        ).fetchall()

    counts: dict[str, int] = {}
    for r in rows:
        try:
            for sg in json.loads(r["subgenres_json"] or "[]"):
                name = str(sg).strip()
                if name:
                    counts[name] = counts.get(name, 0) + 1
        except Exception:
            pass

    return [
        {"name": k, "count": v}
        for k, v in sorted(counts.items(), key=lambda kv: kv[1], reverse=True)[:limit]
    ]


async def get_top_genres(
    db: Database,
    user_id: str,
    start_utc: str | None,
    end_utc: str | None,
    limit: int = 8,
) -> list[dict[str, Any]]:
    """Aggregate top primary genres (preferring grounded artist_vibes, falling back to Jellyfin track genres)."""
    where_sql, time_params = _time_clause(start_utc, end_utc)
    async with db.connect() as conn:
        rows = await (
            await conn.execute(
                f"""
                SELECT av.primary_genres_json, t.genres_json
                FROM play_events pe
                JOIN tracks t ON t.id = pe.track_id
                LEFT JOIN track_artists ta ON ta.track_id = t.id AND ta.role = 'artist'
                LEFT JOIN artist_vibes av ON av.artist_id = ta.artist_id
                WHERE pe.user_id = ? AND {where_sql}
                """,
                [user_id, *time_params],
            )
        ).fetchall()

    counts: dict[str, int] = {}
    for r in rows:
        chosen: list[Any] = []
        if r["primary_genres_json"]:
            try:
                chosen = json.loads(r["primary_genres_json"] or "[]")
            except Exception:
                chosen = []
        if not chosen and r["genres_json"]:
            try:
                chosen = json.loads(r["genres_json"] or "[]")
            except Exception:
                chosen = []
        for g in chosen:
            name = str(g).strip()
            if name:
                counts[name] = counts.get(name, 0) + 1

    return [
        {"name": k, "count": v}
        for k, v in sorted(counts.items(), key=lambda kv: kv[1], reverse=True)[:limit]
    ]
