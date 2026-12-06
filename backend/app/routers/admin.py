"""Admin-only endpoints gated by Jellyfin Policy.IsAdministrator."""

import json
from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel

from app.auth import require_admin
from app.db import Database
from app.services.openrouter import tag_untagged_artists

router = APIRouter(prefix="/api/admin", tags=["admin"])


class SyncTriggerRequest(BaseModel):
    full_backfill: bool = False


class CopyUpdateRequest(BaseModel):
    headline: str
    subtext: str


@router.post("/sync")
async def trigger_sync(
    request: Request,
    payload: SyncTriggerRequest | None = None,
    _admin: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    """Manually trigger Playback Reporting sync (or full backfill)."""
    full_backfill = payload.full_backfill if payload else False
    return await request.app.state.sync_worker.run_sync(full_backfill=full_backfill)


@router.post("/vibes/tag")
async def trigger_vibe_tagging(
    request: Request,
    _admin: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    """Trigger OpenRouter batch vibe tagging for untagged artists."""
    return await tag_untagged_artists(
        request.app.state.db, request.app.state.settings
    )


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
    _admin: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    """Return sync state, user counts, and untagged artist queue count."""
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

    return {
        "sync_state": sync_rows,
        "user_count": user_count,
        "play_count": play_count,
        "untagged_artists": untagged_artists,
        "openrouter_configured": bool(request.app.state.settings.openrouter_api_key),
    }
