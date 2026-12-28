"""Admin-only endpoints gated by Jellyfin Policy.IsAdministrator or admin API key scope."""

import json
import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from app.auth import require_admin, require_scope
from app.db import Database
from app.services import api_keys
from app.services.openrouter import (
    CONTROLLED_MOODS,
    CURRENT_PROMPT_VERSION,
    tag_untagged_artists,
)

router = APIRouter(prefix="/api/admin", tags=["admin"])


class SyncTriggerRequest(BaseModel):
    full_backfill: bool = False


class VibeTagRequest(BaseModel):
    mode: str = Field("untagged", pattern="^(untagged|upgrade_legacy|artist_ids)$")
    artist_ids: list[int] | None = None
    force_refresh_sources: bool = False
    limit: int | None = Field(None, ge=1, le=50)


class VibeOverrideRequest(BaseModel):
    primary_genres: list[str]
    subgenres: list[str]
    moods: list[str]
    energy: int = Field(..., ge=1, le=5)
    valence: int = Field(..., ge=1, le=5)
    vibe_summary: str = ""
    manually_locked: bool = True


class CopyUpdateRequest(BaseModel):
    headline: str
    subtext: str


@router.post("/sync")
async def trigger_sync(
    request: Request,
    payload: SyncTriggerRequest | None = None,
    auth_ctx: api_keys.AuthContext = Depends(require_scope("admin")),
) -> dict[str, Any]:
    """Manually trigger Playback Reporting sync (or full backfill)."""
    started = time.perf_counter()
    full_backfill = payload.full_backfill if payload else False
    res = await request.app.state.sync_worker.run_sync(full_backfill=full_backfill)
    if auth_ctx.api_key_id is not None:
        await api_keys.record_audit_log(
            request.app.state.db, auth_ctx.api_key_id, auth_ctx.user["user_id"], "rest",
            "POST /api/admin/sync", 200,
            int((time.perf_counter() - started) * 1000), request.app.state.settings,
        )
    return res


@router.post("/vibes/tag")
async def trigger_vibe_tagging(
    request: Request,
    payload: VibeTagRequest | None = None,
    auth_ctx: api_keys.AuthContext = Depends(require_scope("admin")),
) -> dict[str, Any]:
    """Trigger grounded OpenRouter batch tagging (untagged, upgrade_legacy, or artist_ids)."""
    started = time.perf_counter()
    req = payload or VibeTagRequest()
    res = await tag_untagged_artists(
        request.app.state.db,
        request.app.state.settings,
        batch_size=req.limit,
        mode=req.mode,
        artist_ids=req.artist_ids,
        force_refresh_sources=req.force_refresh_sources,
    )
    if auth_ctx.api_key_id is not None:
        await api_keys.record_audit_log(
            request.app.state.db, auth_ctx.api_key_id, auth_ctx.user["user_id"], "rest",
            "POST /api/admin/vibes/tag", 200,
            int((time.perf_counter() - started) * 1000), request.app.state.settings,
        )
    return res


@router.get("/vibes/inspect/{artist_id}")
async def inspect_artist_vibes(
    artist_id: int,
    request: Request,
    _auth_ctx: api_keys.AuthContext = Depends(require_scope("admin")),
) -> dict[str, Any]:
    """Inspect current synthesized artist_vibes alongside raw MusicBrainz/Last.fm/Jellyfin tags."""
    db: Database = request.app.state.db
    async with db.connect() as conn:
        artist = await (
            await conn.execute(
                "SELECT id, name, musicbrainz_id, jellyfin_artist_id FROM artists WHERE id = ?",
                (artist_id,),
            )
        ).fetchone()
        if not artist:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Artist not found"
            )
        vibe = await (
            await conn.execute(
                """
                SELECT primary_genres_json, subgenres_json, moods_json, energy, valence,
                       confidence, grounding_source, manually_locked, prompt_version,
                       vibe_summary, model_used, tagged_at
                FROM artist_vibes
                WHERE artist_id = ?
                """,
                (artist_id,),
            )
        ).fetchone()
        src = await (
            await conn.execute(
                """
                SELECT musicbrainz_genres_json, musicbrainz_tags_json, lastfm_tags_json, fetched_at
                FROM artist_tag_sources
                WHERE artist_id = ?
                """,
                (artist_id,),
            )
        ).fetchone()
        t_rows = await (
            await conn.execute(
                """
                SELECT DISTINCT t.genres_json
                FROM tracks t
                JOIN track_artists ta ON ta.track_id = t.id
                WHERE ta.artist_id = ? AND t.is_orphaned = 0
                LIMIT 20
                """,
                (artist_id,),
            )
        ).fetchall()

    jf_genres: list[str] = []
    for tr in t_rows:
        try:
            for g in json.loads(tr["genres_json"] or "[]"):
                if g and g not in jf_genres:
                    jf_genres.append(g)
        except Exception:
            pass

    return {
        "artist": {
            "id": artist["id"],
            "name": artist["name"],
            "musicbrainz_id": artist["musicbrainz_id"],
            "jellyfin_artist_id": artist["jellyfin_artist_id"],
        },
        "vibes": (
            {
                "primary_genres": json.loads(vibe["primary_genres_json"] or "[]"),
                "subgenres": json.loads(vibe["subgenres_json"] or "[]"),
                "moods": json.loads(vibe["moods_json"] or "[]"),
                "energy": vibe["energy"],
                "valence": vibe["valence"],
                "confidence": vibe["confidence"],
                "grounding_source": vibe["grounding_source"],
                "manually_locked": bool(vibe["manually_locked"]),
                "prompt_version": vibe["prompt_version"],
                "vibe_summary": vibe["vibe_summary"],
                "model_used": vibe["model_used"],
                "tagged_at": vibe["tagged_at"],
            }
            if vibe
            else None
        ),
        "sources": {
            "jellyfin_genres": jf_genres,
            "musicbrainz_genres": json.loads(src["musicbrainz_genres_json"]) if src else [],
            "musicbrainz_tags": json.loads(src["musicbrainz_tags_json"]) if src else [],
            "lastfm_tags": json.loads(src["lastfm_tags_json"]) if src else [],
            "fetched_at": src["fetched_at"] if src else None,
        },
    }


@router.put("/vibes/{artist_id}")
async def override_artist_vibes(
    artist_id: int,
    payload: VibeOverrideRequest,
    request: Request,
    _auth_ctx: api_keys.AuthContext = Depends(require_scope("admin")),
) -> dict[str, Any]:
    """Manually override an artist's genres/vibes and optionally lock against auto re-tagging."""
    valid_moods = set(CONTROLLED_MOODS)
    invalid = [m for m in payload.moods if m not in valid_moods]
    if invalid:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid mood(s): {invalid}. Allowed: {CONTROLLED_MOODS}",
        )

    db: Database = request.app.state.db
    async with db.write_lock:
        async with db.connect() as conn:
            exists = await (
                await conn.execute("SELECT id FROM artists WHERE id = ?", (artist_id,))
            ).fetchone()
            if not exists:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND, detail="Artist not found"
                )
            await conn.execute(
                """
                INSERT OR REPLACE INTO artist_vibes (
                    artist_id, primary_genres_json, subgenres_json, moods_json,
                    energy, valence, confidence, grounding_source,
                    manually_locked, prompt_version, vibe_summary, model_used, tagged_at
                )
                VALUES (?, ?, ?, ?, ?, ?, 1.0, 'manual', ?, ?, ?, 'manual', strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
                """,
                (
                    artist_id,
                    json.dumps(payload.primary_genres),
                    json.dumps(payload.subgenres),
                    json.dumps(payload.moods),
                    payload.energy,
                    payload.valence,
                    1 if payload.manually_locked else 0,
                    CURRENT_PROMPT_VERSION,
                    payload.vibe_summary[:300],
                ),
            )
            await conn.commit()

    return {
        "artist_id": artist_id,
        "grounding_source": "manual",
        "manually_locked": payload.manually_locked,
    }


@router.get("/copy")
async def list_copy(
    request: Request,
    _admin: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    """List editable Wrapped copy templates."""
    db: Database = request.app.state.db
    async with db.connect() as conn:
        rows = await (
            await conn.execute(
                "SELECT template_key, copy_json, generated_at FROM llm_copy_cache ORDER BY template_key"
            )
        ).fetchall()
    return {
        "templates": [
            {
                "template_key": r["template_key"],
                **json.loads(r["copy_json"]),
                "generated_at": r["generated_at"],
            }
            for r in rows
        ]
    }


@router.put("/copy/{template_key}")
async def update_copy(
    template_key: str,
    payload: CopyUpdateRequest,
    request: Request,
    _admin: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    """Update a Wrapped copy template."""
    db: Database = request.app.state.db
    copy_json = json.dumps({"headline": payload.headline, "subtext": payload.subtext})
    async with db.write_lock:
        async with db.connect() as conn:
            await conn.execute(
                """
                INSERT INTO llm_copy_cache (template_key, copy_json, generated_at)
                VALUES (?, ?, strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
                ON CONFLICT(template_key) DO UPDATE SET
                    copy_json = excluded.copy_json,
                    generated_at = excluded.generated_at
                """,
                (template_key, copy_json),
            )
            await conn.commit()
    return {"template_key": template_key, "headline": payload.headline, "subtext": payload.subtext}


@router.get("/status")
async def admin_status(
    request: Request,
    auth_ctx: api_keys.AuthContext = Depends(require_scope("admin")),
) -> dict[str, Any]:
    """Return sync state, user counts, and vibe grounding queue counts."""
    started = time.perf_counter()
    db: Database = request.app.state.db
    async with db.connect() as conn:
        sync_rows = {
            r["key"]: r["value"]
            for r in await (
                await conn.execute("SELECT key, value FROM sync_state")
            ).fetchall()
        }
        user_count = (
            await (await conn.execute("SELECT COUNT(*) FROM users")).fetchone()
        )[0]
        play_count = (
            await (
                await conn.execute("SELECT COUNT(*) FROM play_events")
            ).fetchone()
        )[0]
        untagged_artists = (
            await (
                await conn.execute(
                    """
                    SELECT COUNT(*) FROM artists a
                    LEFT JOIN artist_vibes av ON av.artist_id = a.id
                    WHERE av.artist_id IS NULL
                    """
                )
            ).fetchone()
        )[0]
        legacy_vibes_count = (
            await (
                await conn.execute(
                    """
                    SELECT COUNT(*) FROM artist_vibes
                    WHERE manually_locked = 0
                      AND (prompt_version < ? OR grounding_source = 'legacy')
                    """,
                    (CURRENT_PROMPT_VERSION,),
                )
            ).fetchone()
        )[0]
        low_confidence_count = (
            await (
                await conn.execute(
                    """
                    SELECT COUNT(*) FROM artist_vibes
                    WHERE confidence IS NOT NULL AND confidence < 0.6
                    """
                )
            ).fetchone()
        )[0]

    settings = request.app.state.settings
    if auth_ctx.api_key_id is not None:
        await api_keys.record_audit_log(
            db, auth_ctx.api_key_id, auth_ctx.user["user_id"], "rest",
            "GET /api/admin/status", 200,
            int((time.perf_counter() - started) * 1000), settings,
        )
    return {
        "sync_state": sync_rows,
        "user_count": user_count,
        "play_count": play_count,
        "untagged_artists": untagged_artists,
        "legacy_vibes_count": legacy_vibes_count,
        "low_confidence_count": low_confidence_count,
        "openrouter_configured": bool(settings.openrouter_api_key),
        "lastfm_configured": bool(settings.lastfm_api_key),
        "musicbrainz_enabled": settings.musicbrainz_enabled,
        "web_fallback_enabled": settings.openrouter_web_fallback,
    }
