"""Authentication endpoints backed by Jellyfin."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel

from app.auth import clear_session_cookie, get_current_user, set_session_cookie
from app.config import Settings
from app.db import Database
from app.services.jellyfin_client import JellyfinAuthError, JellyfinClient

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginRequest(BaseModel):
    username: str
    password: str


@router.post("/login")
async def login(
    payload: LoginRequest, request: Request, response: Response
) -> dict[str, Any]:
    """Verify Jellyfin credentials, auto-provision user, and issue signed cookie."""
    jf_client: JellyfinClient = request.app.state.jellyfin_client
    settings: Settings = request.app.state.settings
    db: Database = request.app.state.db

    try:
        auth_result = await jf_client.authenticate_user(
            payload.username, payload.password
        )
    except JellyfinAuthError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=str(exc),
        ) from exc

    async with db.write_lock:
        async with db.connect() as conn:
            await conn.execute(
                """
                INSERT INTO users (
                    jellyfin_user_id, username, display_name, is_admin,
                    timezone, last_login_at
                )
                VALUES (?, ?, ?, ?, ?, strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
                ON CONFLICT(jellyfin_user_id) DO UPDATE SET
                    username = excluded.username,
                    display_name = excluded.display_name,
                    is_admin = excluded.is_admin,
                    last_login_at = excluded.last_login_at
                """,
                (
                    auth_result.user_id,
                    auth_result.username,
                    auth_result.display_name,
                    1 if auth_result.is_admin else 0,
                    settings.jellyfin_tz,
                ),
            )
            await conn.commit()

            cursor = await conn.execute(
                """
                SELECT jellyfin_user_id, username, display_name, is_admin,
                       timezone, min_play_sec, allow_shared_blend, last_login_at
                FROM users
                WHERE jellyfin_user_id = ?
                """,
                (auth_result.user_id,),
            )
            row = await cursor.fetchone()

    set_session_cookie(response, auth_result.user_id, settings)
    return {
        "user_id": row["jellyfin_user_id"],
        "username": row["username"],
        "display_name": row["display_name"],
        "is_admin": bool(row["is_admin"]),
        "timezone": row["timezone"],
        "min_play_sec": row["min_play_sec"],
        "allow_shared_blend": bool(row["allow_shared_blend"]),
        "last_login_at": row["last_login_at"],
    }


@router.post("/logout")
async def logout(request: Request, response: Response) -> dict[str, str]:
    """Clear the session cookie."""
    clear_session_cookie(response, request.app.state.settings)
    return {"status": "logged_out"}


@router.get("/me")
async def me(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    """Return the authenticated user's profile."""
    return user
