"""Partner Blend analytics engine (requires mutual allow_shared_blend = true)."""

import json
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from fastapi import HTTPException, status

from app.db import Database


async def compute_partner_blend(
    db: Database,
    user: dict[str, Any],
    partner_user_id: str,
) -> dict[str, Any]:
    """Compute aggregated Partner Blend comparison without exposing raw timestamps."""
    if not user["allow_shared_blend"]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You must enable allow_shared_blend to use Partner Blend",
        )
    if partner_user_id == user["user_id"]:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot blend with yourself",
        )

    async with db.connect() as conn:
        partner_row = await (
            await conn.execute(
                """
                SELECT jellyfin_user_id, username, display_name, timezone, allow_shared_blend
                FROM users
                WHERE jellyfin_user_id = ?
                """,
                (partner_user_id,),
            )
        ).fetchone()

        if not partner_row or not partner_row["allow_shared_blend"]:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Partner has not opted in to Partner Blend",
            )

        # Shared top artists + who played each first (without exposing raw timestamps)
        shared_artists_rows = await (
            await conn.execute(
                """
                WITH u_stats AS (
                    SELECT ta.artist_id, COUNT(*) AS plays, SUM(pe.play_duration_sec) AS sec,
                           MIN(pe.played_at_utc) AS first_play
                    FROM play_events pe
                    JOIN track_artists ta ON ta.track_id = pe.track_id AND ta.role = 'artist'
                    WHERE pe.user_id = ? AND pe.is_qualified = 1
                    GROUP BY ta.artist_id
                ),
                p_stats AS (
                    SELECT ta.artist_id, COUNT(*) AS plays, SUM(pe.play_duration_sec) AS sec,
                           MIN(pe.played_at_utc) AS first_play
                    FROM play_events pe
                    JOIN track_artists ta ON ta.track_id = pe.track_id AND ta.role = 'artist'
                    WHERE pe.user_id = ? AND pe.is_qualified = 1
                    GROUP BY ta.artist_id
                )
                SELECT
                    a.id, a.name, a.art_cache_key,
                    u.plays AS user_plays, ROUND(u.sec / 60.0, 1) AS user_minutes,
                    p.plays AS partner_plays, ROUND(p.sec / 60.0, 1) AS partner_minutes,
                    CASE WHEN u.first_play <= p.first_play THEN 'you' ELSE 'partner' END AS first_listener
                FROM u_stats u
                JOIN p_stats p ON p.artist_id = u.artist_id
                JOIN artists a ON a.id = u.artist_id
                ORDER BY (u.plays + p.plays) DESC
                LIMIT 15
                """,
                (user["user_id"], partner_user_id),
            )
        ).fetchall()

        # Shared top tracks
        shared_tracks_rows = await (
            await conn.execute(
                """
                WITH u_t AS (
                    SELECT pe.track_id, COUNT(*) AS plays, MIN(pe.played_at_utc) AS first_play
                    FROM play_events pe
                    WHERE pe.user_id = ? AND pe.is_qualified = 1
                    GROUP BY pe.track_id
                ),
                p_t AS (
                    SELECT pe.track_id, COUNT(*) AS plays, MIN(pe.played_at_utc) AS first_play
                    FROM play_events pe
                    WHERE pe.user_id = ? AND pe.is_qualified = 1
                    GROUP BY pe.track_id
                )
                SELECT
                    t.id, t.title, t.album_name, t.art_cache_key,
                    COALESCE(MIN(a.name), 'Unknown Artist') AS artist_name,
                    u.plays AS user_plays, p.plays AS partner_plays,
                    CASE WHEN u.first_play <= p.first_play THEN 'you' ELSE 'partner' END AS first_listener
                FROM u_t u
                JOIN p_t p ON p.track_id = u.track_id
                JOIN tracks t ON t.id = u.track_id
                LEFT JOIN track_artists ta ON ta.track_id = t.id AND ta.role = 'artist'
                LEFT JOIN artists a ON a.id = ta.artist_id
                GROUP BY t.id
                ORDER BY (u.plays + p.plays) DESC
                LIMIT 10
                """,
                (user["user_id"], partner_user_id),
            )
        ).fetchall()

        # Total distinct artists per user for Jaccard-based compatibility
        u_total_artists = (
            await (
                await conn.execute(
                    """
                    SELECT COUNT(DISTINCT ta.artist_id)
                    FROM play_events pe
                    JOIN track_artists ta ON ta.track_id = pe.track_id AND ta.role = 'artist'
                    WHERE pe.user_id = ? AND pe.is_qualified = 1
                    """,
                    (user["user_id"],),
                )
            ).fetchone()
        )[0]
        p_total_artists = (
            await (
                await conn.execute(
                    """
                    SELECT COUNT(DISTINCT ta.artist_id)
                    FROM play_events pe
                    JOIN track_artists ta ON ta.track_id = pe.track_id AND ta.role = 'artist'
                    WHERE pe.user_id = ? AND pe.is_qualified = 1
                    """,
                    (partner_user_id,),
                )
            ).fetchone()
        )[0]

        # Mood / energy / valence comparison
        async def _vibe_profile(uid: str) -> dict[str, Any]:
            v_row = await (
                await conn.execute(
                    """
                    SELECT AVG(av.energy) AS avg_energy, AVG(av.valence) AS avg_valence,
                           GROUP_CONCAT(av.moods_json, '|') AS moods_blob
                    FROM play_events pe
                    JOIN track_artists ta ON ta.track_id = pe.track_id AND ta.role = 'artist'
                    JOIN artist_vibes av ON av.artist_id = ta.artist_id
                    WHERE pe.user_id = ? AND pe.is_qualified = 1
                    """,
                    (uid,),
                )
            ).fetchone()
            mood_counts: dict[str, int] = {}
            if v_row and v_row["moods_blob"]:
                for chunk in v_row["moods_blob"].split("|"):
                    try:
                        for m in json.loads(chunk):
                            mood_counts[m] = mood_counts.get(m, 0) + 1
                    except Exception:
                        pass
            top_moods = [
                k for k, _ in sorted(mood_counts.items(), key=lambda x: x[1], reverse=True)[:4]
            ]
            return {
                "avg_energy": round(v_row["avg_energy"], 2) if v_row and v_row["avg_energy"] else 3.0,
                "avg_valence": round(v_row["avg_valence"], 2) if v_row and v_row["avg_valence"] else 3.0,
                "top_moods": top_moods,
            }

        user_vibes = await _vibe_profile(user["user_id"])
        partner_vibes = await _vibe_profile(partner_user_id)

        # 24h listening-hour overlap (normalized proportions)
        async def _hour_hist(uid: str, tz_str: str) -> list[float]:
            tz = ZoneInfo(tz_str)
            rows = await (
                await conn.execute(
                    "SELECT played_at_utc FROM play_events WHERE user_id = ? AND is_qualified = 1",
                    (uid,),
                )
            ).fetchall()
            counts = [0] * 24
            for r in rows:
                dt = datetime.fromisoformat(r["played_at_utc"].replace("Z", "+00:00")).astimezone(tz)
                counts[dt.hour] += 1
            total = sum(counts) or 1
            return [round((c / total) * 100, 1) for c in counts]

        u_hours = await _hour_hist(user["user_id"], user["timezone"])
        p_hours = await _hour_hist(partner_user_id, partner_row["timezone"])

    union_artists = max(1, (u_total_artists + p_total_artists - len(shared_artists_rows)))
    artist_overlap = len(shared_artists_rows) / union_artists
    vibe_similarity = 1.0 - (
        abs(user_vibes["avg_energy"] - partner_vibes["avg_energy"])
        + abs(user_vibes["avg_valence"] - partner_vibes["avg_valence"])
    ) / 8.0
    compatibility_score = min(
        99,
        max(10, round((artist_overlap * 65 + max(0.0, vibe_similarity) * 35))),
    )

    return {
        "partner": {
            "user_id": partner_row["jellyfin_user_id"],
            "username": partner_row["username"],
            "display_name": partner_row["display_name"],
        },
        "compatibility_score": compatibility_score,
        "shared_artists": [dict(r) for r in shared_artists_rows],
        "shared_tracks": [dict(r) for r in shared_tracks_rows],
        "vibes": {
            "you": user_vibes,
            "partner": partner_vibes,
        },
        "hourly_overlap": [
            {"hour": h, "you_pct": u_hours[h], "partner_pct": p_hours[h]}
            for h in range(24)
        ],
    }
