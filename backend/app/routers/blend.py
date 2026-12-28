"""Partner Blend endpoints."""

import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from app.auth import require_scope
from app.db import Database
from app.services import api_keys
from app.services.blend import compute_partner_blend

router = APIRouter(prefix="/api/blend", tags=["blend"])


@router.get("/partners")
async def list_partners(
    request: Request,
    user: str | None = Query(None),
    auth_ctx: api_keys.AuthContext = Depends(require_scope("blend:read")),
) -> dict[str, Any]:
    """List mutually opted-in Blend partners."""
    started = time.perf_counter()
    db: Database = request.app.state.db
    target = await api_keys.resolve_target_user(db, auth_ctx, user)
    if not target["allow_shared_blend"]:
        if auth_ctx.api_key_id is not None:
            await api_keys.record_audit_log(
                db, auth_ctx.api_key_id, target["user_id"], "rest",
                "GET /api/blend/partners", 403,
                int((time.perf_counter() - started) * 1000), request.app.state.settings,
            )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Enable allow_shared_blend in your settings to view Blend partners",
        )
    async with db.connect() as conn:
        rows = await (
            await conn.execute(
                """
                SELECT jellyfin_user_id, username, display_name
                FROM users
                WHERE allow_shared_blend = 1 AND jellyfin_user_id != ?
                ORDER BY display_name COLLATE NOCASE ASC
                """,
                (target["user_id"],),
            )
        ).fetchall()
    if auth_ctx.api_key_id is not None:
        await api_keys.record_audit_log(
            db, auth_ctx.api_key_id, target["user_id"], "rest",
            "GET /api/blend/partners", 200,
            int((time.perf_counter() - started) * 1000), request.app.state.settings,
        )
    return {
        "partners": [
            {
                "user_id": r["jellyfin_user_id"],
                "username": r["username"],
                "display_name": r["display_name"],
            }
            for r in rows
        ]
    }


@router.get("/{partner_user_id}")
async def get_blend(
    partner_user_id: str,
    request: Request,
    user: str | None = Query(None),
    auth_ctx: api_keys.AuthContext = Depends(require_scope("blend:read")),
) -> dict[str, Any]:
    """Compute aggregated Partner Blend metrics for mutually opted-in users."""
    started = time.perf_counter()
    db: Database = request.app.state.db
    target = await api_keys.resolve_target_user(db, auth_ctx, user)
    try:
        res = await compute_partner_blend(db, target, partner_user_id)
    except HTTPException as exc:
        if auth_ctx.api_key_id is not None:
            await api_keys.record_audit_log(
                db, auth_ctx.api_key_id, target["user_id"], "rest",
                "GET /api/blend/{partner}", exc.status_code,
                int((time.perf_counter() - started) * 1000), request.app.state.settings,
            )
        raise
    if auth_ctx.api_key_id is not None:
        await api_keys.record_audit_log(
            db, auth_ctx.api_key_id, target["user_id"], "rest",
            "GET /api/blend/{partner}", 200,
            int((time.perf_counter() - started) * 1000), request.app.state.settings,
        )
    return res
