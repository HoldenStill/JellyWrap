"""Wrapped story deck endpoints."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel

from app.auth import get_current_user
from app.db import Database
from app.services.wrapped import generate_wrapped_snapshot

router = APIRouter(prefix="/api/wrapped", tags=["wrapped"])


class WrappedGenerateRequest(BaseModel):
    period_key: str
    start: str | None = None
    end: str | None = None


@router.get("")
async def list_wrapped(
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """List saved Wrapped snapshots for the authenticated user."""
    db: Database = request.app.state.db
    async with db.connect() as conn:
        rows = await (
            await conn.execute(
                """
                SELECT period_key, generated_at
                FROM wrapped_snapshots
                WHERE user_id = ?
                ORDER BY generated_at DESC
                """,
                (user["user_id"],),
            )
        ).fetchall()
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
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Generate and store a Wrapped snapshot for the authenticated user."""
    db: Database = request.app.state.db
    return await generate_wrapped_snapshot(
        db,
        user,
        payload.period_key,
        payload.start,
        payload.end,
        settings=request.app.state.settings,
        jf_client=request.app.state.jellyfin_client,
    )


@router.get("/{period_key}")
async def get_wrapped(
    period_key: str,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Retrieve a stored Wrapped snapshot for the authenticated user."""
    import json

    db: Database = request.app.state.db
    async with db.connect() as conn:
        row = await (
            await conn.execute(
                """
                SELECT payload_json, generated_at
                FROM wrapped_snapshots
                WHERE user_id = ? AND period_key = ?
                """,
                (user["user_id"], period_key),
            )
        ).fetchone()
    if not row:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Wrapped snapshot not found",
        )
    data = json.loads(row["payload_json"])
    data["generated_at"] = row["generated_at"]
    return data
