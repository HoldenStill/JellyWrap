"""Per-user preferences and Partner Blend opt-in endpoints."""

from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, field_validator

from app.auth import get_current_user
from app.db import Database

router = APIRouter(prefix="/api/users", tags=["users"])


class PreferencesPatch(BaseModel):
    timezone: str | None = None
    min_play_sec: int | None = None
    allow_shared_blend: bool | None = None

    @field_validator("timezone")
    @classmethod
    def _validate_timezone(cls, v: str | None) -> str | None:
        if v is None:
            return None
        try:
            ZoneInfo(v)
        except ZoneInfoNotFoundError as exc:
            raise ValueError(f"Invalid timezone: {v}") from exc
        return v

    @field_validator("min_play_sec")
    @classmethod
    def _validate_min_play_sec(cls, v: int | None) -> int | None:
        if v is not None and (v < 0 or v > 3600):
            raise ValueError("min_play_sec must be between 0 and 3600")
        return v


@router.get("/me/preferences")
async def get_my_preferences(
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Return the current user's preferences."""
    return {
        "timezone": user["timezone"],
        "min_play_sec": user["min_play_sec"],
        "allow_shared_blend": user["allow_shared_blend"],
    }


@router.patch("/me/preferences")
async def update_my_preferences(
    payload: PreferencesPatch,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Update the current user's preferences (strictly scoped to session user_id)."""
    new_tz = payload.timezone if payload.timezone is not None else user["timezone"]
    new_min = (
        payload.min_play_sec
        if payload.min_play_sec is not None
        else user["min_play_sec"]
    )
    new_blend = (
        payload.allow_shared_blend
        if payload.allow_shared_blend is not None
        else user["allow_shared_blend"]
    )

    db: Database = request.app.state.db
    async with db.write_lock:
        async with db.connect() as conn:
            await conn.execute(
                """
                UPDATE users
                SET timezone = ?, min_play_sec = ?, allow_shared_blend = ?
                WHERE jellyfin_user_id = ?
                """,
                (new_tz, new_min, 1 if new_blend else 0, user["user_id"]),
            )
            await conn.commit()

    return {
        "timezone": new_tz,
        "min_play_sec": new_min,
        "allow_shared_blend": new_blend,
    }


@router.get("/blend-partners")
async def list_blend_partners(
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """List other users eligible for Partner Blend (mutual opt-in required)."""
    if not user["allow_shared_blend"]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Enable allow_shared_blend in your settings to view Blend partners",
        )

    db: Database = request.app.state.db
    async with db.connect() as conn:
        cursor = await conn.execute(
            """
            SELECT jellyfin_user_id, username, display_name
            FROM users
            WHERE allow_shared_blend = 1 AND jellyfin_user_id != ?
            ORDER BY display_name COLLATE NOCASE ASC
            """,
            (user["user_id"],),
        )
        rows = await cursor.fetchall()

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
