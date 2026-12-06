"""Partner Blend endpoints."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.auth import get_current_user
from app.db import Database
from app.services.blend import compute_partner_blend

router = APIRouter(prefix="/api/blend", tags=["blend"])


@router.get("/partners")
async def list_partners(
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """List mutually opted-in Blend partners."""
    if not user["allow_shared_blend"]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Enable allow_shared_blend in your settings to view Blend partners",
        )
    db: Database = request.app.state.db
    async with db.connect() as conn:
        rows = await (
            await conn.execute(
                """
                SELECT jellyfin_user_id, username, display_name
                FROM users
                WHERE allow_shared_blend = 1 AND jellyfin_user_id != ?
                ORDER BY display_name COLLATE NOCASE ASC
                """,
                (user["user_id"],),
            )
        ).fetchall()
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
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Compute aggregated Partner Blend metrics for mutually opted-in users."""
    db: Database = request.app.state.db
    return await compute_partner_blend(db, user, partner_user_id)
