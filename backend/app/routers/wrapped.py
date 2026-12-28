"""Wrapped story deck endpoints."""

import json
import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel

from app.auth import require_scope
from app.db import Database
from app.services import api_keys
from app.services.wrapped import generate_wrapped_snapshot

router = APIRouter(prefix="/api/wrapped", tags=["wrapped"])


class WrappedGenerateRequest(BaseModel):
    period_key: str
    start: str | None = None
    end: str | None = None
    user: str | None = None


@router.get("")
async def list_wrapped(
    request: Request,
    user: str | None = Query(None),
    auth_ctx: api_keys.AuthContext = Depends(require_scope("stats:read")),
) -> dict[str, Any]:
    """List saved Wrapped snapshots for the authenticated user."""
    started = time.perf_counter()
    db: Database = request.app.state.db
    target = await api_keys.resolve_target_user(db, auth_ctx, user)
    async with db.connect() as conn:
        rows = await (
            await conn.execute(
                """
                SELECT period_key, generated_at
                FROM wrapped_snapshots
                WHERE user_id = ?
                ORDER BY generated_at DESC
                """,
                (target["user_id"],),
            )
        ).fetchall()
    if auth_ctx.api_key_id is not None:
        await api_keys.record_audit_log(
            db, auth_ctx.api_key_id, target["user_id"], "rest",
            "GET /api/wrapped", 200,
            int((time.perf_counter() - started) * 1000), request.app.state.settings,
        )
    return {
        "snapshots": [
            {"period_key": r["period_key"], "generated_at": r["generated_at"]}
            for r in rows
        ]
    }


@router.post("/generate")
async def generate_wrapped(
    payload: WrappedGenerateRequest,
    request: Request,
    auth_ctx: api_keys.AuthContext = Depends(require_scope("stats:read")),
) -> dict[str, Any]:
    """Generate and store a Wrapped snapshot for the authenticated user."""
    started = time.perf_counter()
    db: Database = request.app.state.db
    target = await api_keys.resolve_target_user(db, auth_ctx, payload.user)
    res = await generate_wrapped_snapshot(
        db,
        target,
        payload.period_key,
        payload.start,
        payload.end,
        settings=request.app.state.settings,
        jf_client=request.app.state.jellyfin_client,
    )
    if auth_ctx.api_key_id is not None:
        await api_keys.record_audit_log(
            db, auth_ctx.api_key_id, target["user_id"], "rest",
            "POST /api/wrapped/generate", 200,
            int((time.perf_counter() - started) * 1000), request.app.state.settings,
        )
    return res


@router.get("/{period_key}")
async def get_wrapped(
    period_key: str,
    request: Request,
    user: str | None = Query(None),
    auth_ctx: api_keys.AuthContext = Depends(require_scope("stats:read")),
) -> dict[str, Any]:
    """Retrieve a stored Wrapped snapshot for the authenticated user."""
    started = time.perf_counter()
    db: Database = request.app.state.db
    target = await api_keys.resolve_target_user(db, auth_ctx, user)
    async with db.connect() as conn:
        row = await (
            await conn.execute(
                """
                SELECT payload_json, generated_at
                FROM wrapped_snapshots
                WHERE user_id = ? AND period_key = ?
                """,
                (target["user_id"], period_key),
            )
        ).fetchone()
    if not row:
        if auth_ctx.api_key_id is not None:
            await api_keys.record_audit_log(
                db, auth_ctx.api_key_id, target["user_id"], "rest",
                "GET /api/wrapped/{period_key}", 404,
                int((time.perf_counter() - started) * 1000), request.app.state.settings,
            )
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wrapped snapshot not found",
        )
    data = json.loads(row["payload_json"])
    data["generated_at"] = row["generated_at"]
    if auth_ctx.api_key_id is not None:
        await api_keys.record_audit_log(
            db, auth_ctx.api_key_id, target["user_id"], "rest",
            "GET /api/wrapped/{period_key}", 200,
            int((time.perf_counter() - started) * 1000), request.app.state.settings,
        )
    return data
