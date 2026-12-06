"""Wrapped snapshot builder and retrieval service."""

import json
from typing import Any

from app.config import Settings
from app.db import Database
from app.services import analytics
from app.services.jellyfin_client import JellyfinClient
from app.services.openrouter import generate_personalized_wrapped_copy


def _resolve_period_bounds(
    period_key: str,
    tz_name: str,
    start: str | None = None,
    end: str | None = None,
) -> tuple[str | None, str | None]:
    if period_key.isdigit() and len(period_key) == 4:
        return analytics.resolve_date_range(
            "custom", tz_name, f"{period_key}-01-01", f"{period_key}-12-31"
        )
    if start and end:
        return analytics.resolve_date_range("custom", tz_name, start, end)
    return analytics.resolve_date_range(period_key, tz_name)


def _listening_persona(matrix: list[list[int]]) -> str:
    """Derive a listening clock persona from the 7x24 heatmap."""
    hour_totals = [sum(matrix[d][h] for d in range(7)) for h in range(24)]
    total = sum(hour_totals)
    if total == 0:
        return "The Quiet Explorer"
    peak_hour = max(range(24), key=lambda h: hour_totals[h])
    if 5 <= peak_hour < 11:
        return "The Early Bird"
    if 11 <= peak_hour < 17:
        return "The Daytime Groover"
    if 17 <= peak_hour < 22:
        return "The Evening Unwinder"
    return "The Night Owl"


async def generate_wrapped_snapshot(
    db: Database,
    user: dict[str, Any],
    period_key: str,
    start: str | None = None,
    end: str | None = None,
    settings: Settings | None = None,
    jf_client: JellyfinClient | None = None,
) -> dict[str, Any]:
    """Compute and persist a Wrapped story deck snapshot for the session user."""
    start_utc, end_utc = _resolve_period_bounds(
        period_key, user["timezone"], start, end
    )
    overview = await analytics.get_overview(
        db, user["user_id"], user["timezone"], start_utc, end_utc
    )
    top_artists = await analytics.get_top_items(
        db, user["user_id"], "artists", "minutes", 5, start_utc, end_utc
    )
    top_tracks = await analytics.get_top_items(
        db, user["user_id"], "tracks", "plays", 5, start_utc, end_utc
    )
    top_albums = await analytics.get_top_items(
        db, user["user_id"], "albums", "minutes", 5, start_utc, end_utc
    )
    heatmap = await analytics.get_heatmap(
        db, user["user_id"], user["timezone"], start_utc, end_utc
    )
    vibes = await analytics.get_vibe_evolution(
        db, user["user_id"], user["timezone"], start_utc, end_utc
    )
    binges = await analytics.get_binges(db, user["user_id"], start_utc, end_utc)
    biggest_day = await analytics.get_biggest_day(
        db, user["user_id"], user["timezone"], start_utc, end_utc
    )
    monthly_timeline = await analytics.get_monthly_timeline(
        db, user["user_id"], user["timezone"], start_utc, end_utc
    )
    top_subgenres = await analytics.get_top_subgenres(
        db, user["user_id"], start_utc, end_utc
    )

    top_artist_detail = None
    if top_artists:
        top_artist_detail = await analytics.get_artist_detail(
            db, user["user_id"], top_artists[0]["id"], user["timezone"]
        )

    total_minutes = float(overview.get("total_minutes") or 0)
    top_artist_share_pct = (
        round((float(top_artists[0]["minutes"]) / total_minutes) * 100, 1)
        if top_artists and total_minutes > 0
        else 0.0
    )

    async with db.connect() as conn:
        copy_rows = await (
            await conn.execute("SELECT template_key, copy_json FROM llm_copy_cache")
        ).fetchall()
    copy_phrases = {r["template_key"]: json.loads(r["copy_json"]) for r in copy_rows}

    # Fetch lyric excerpt from top 5 tracks if Jellyfin client is available
    top_track_lyric: dict[str, Any] | None = None
    if jf_client and top_tracks:
        track_ids = [t["id"] for t in top_tracks[:5]]
        placeholders = ",".join("?" for _ in track_ids)
        async with db.connect() as conn:
            t_rows = await (
                await conn.execute(
                    f"SELECT id, jellyfin_item_id FROM tracks WHERE id IN ({placeholders})",
                    track_ids,
                )
            ).fetchall()
        jf_id_map = {int(r["id"]): r["jellyfin_item_id"] for r in t_rows if r["jellyfin_item_id"]}
        for tr in top_tracks[:5]:
            jf_item_id = jf_id_map.get(int(tr["id"]))
            if not jf_item_id:
                continue
            lines = await jf_client.fetch_track_lyrics(jf_item_id)
            if lines and len(lines) >= 2:
                # Pick 2-4 consecutive lines (skip first line if plenty of lines exist)
                start_idx = 1 if len(lines) >= 6 else 0
                excerpt = lines[start_idx : start_idx + 4]
                top_track_lyric = {
                    "track_title": tr["title"],
                    "artist_name": tr["artist_name"],
                    "lines": excerpt,
                }
                break

    persona = _listening_persona(heatmap)
    personalized_copy: dict[str, str] | None = None
    if settings and settings.openrouter_api_key and overview["total_plays"] > 0:
        try:
            summary_ctx: dict[str, Any] = {
                "period_key": period_key,
                "total_minutes": overview["total_minutes"],
                "longest_streak": overview["longest_streak"],
                "top_artist": top_artists[0]["name"] if top_artists else None,
                "top_artist_share_pct": top_artist_share_pct,
                "persona": persona,
                "top_moods": [m["mood"] for m in vibes.get("moods", [])[:3]],
                "top_subgenres": [s["name"] for s in top_subgenres[:3]],
            }
            if top_track_lyric:
                summary_ctx["top_track_lyric"] = top_track_lyric
            personalized_copy = await generate_personalized_wrapped_copy(
                summary_ctx, settings
            )
        except Exception:
            personalized_copy = None

    if personalized_copy is None:
        intro = copy_phrases.get("intro") or {}
        personalized_copy = {
            "headline": intro.get("headline", "Your Year in Sound"),
            "tagline": intro.get("subtext", "Every minute you spent in your library."),
            "narrative": (
                f"You logged {overview['total_minutes']} minutes across "
                f"{overview['unique_artists']} artists as {persona}."
            ),
        }

    payload = {
        "period_key": period_key,
        "username": user["display_name"],
        "overview": overview,
        "top_artists": top_artists,
        "top_artist_first_played_utc": (
            top_artist_detail["first_played_utc"] if top_artist_detail else None
        ),
        "top_artist_share_pct": top_artist_share_pct,
        "top_tracks": top_tracks,
        "top_track_lyric": top_track_lyric,
        "top_albums": top_albums,
        "persona": persona,
        "heatmap": heatmap,
        "vibes": vibes,
        "top_subgenres": top_subgenres,
        "biggest_day": biggest_day,
        "longest_binge": binges[0] if binges else None,
        "monthly_timeline": monthly_timeline,
        "personalized_copy": personalized_copy,
        "copy": copy_phrases,
    }

    async with db.write_lock:
        async with db.connect() as conn:
            await conn.execute(
                """
                INSERT INTO wrapped_snapshots (user_id, period_key, payload_json, generated_at)
                VALUES (?, ?, ?, strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
                ON CONFLICT(user_id, period_key) DO UPDATE SET
                    payload_json = excluded.payload_json,
                    generated_at = excluded.generated_at
                """,
                (user["user_id"], period_key, json.dumps(payload)),
            )
            await conn.commit()

    return payload
