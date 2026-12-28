"""Signed cookie session management, Bearer API keys, and strict multi-user auth dependencies."""

from collections.abc import Callable
from typing import Any

from fastapi import HTTPException, Request, Response, status
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from app.config import Settings
from app.db import Database
from app.services.api_keys import AuthContext, verify_api_key

SESSION_COOKIE_NAME = "jellywrap_session"


def _serializer(secret: str) -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(secret, salt="jellywrap-session-v1")


def create_session_token(user_id: str, settings: Settings) -> str:
    """Sign a session token containing only the verified Jellyfin user_id."""
    return _serializer(settings.session_secret).dumps({"uid": user_id})


def verify_session_token(token: str, settings: Settings) -> str | None:
    """Verify signed session token and return user_id, or None if invalid/expired."""
    try:
        data = _serializer(settings.session_secret).loads(
            token, max_age=settings.session_max_age_sec
        )
        uid = data.get("uid")
        return str(uid) if uid else None
    except (BadSignature, SignatureExpired):
        return None


def set_session_cookie(
    response: Response, user_id: str, settings: Settings
) -> None:
    """Attach signed HttpOnly session cookie to response."""
    token = create_session_token(user_id, settings)
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        httponly=True,
        secure=settings.session_secure,
        samesite="lax",
        max_age=settings.session_max_age_sec,
        path="/",
    )


def clear_session_cookie(response: Response, settings: Settings) -> None:
    """Remove session cookie from client."""
    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        httponly=True,
        secure=settings.session_secure,
        samesite="lax",
        path="/",
    )


def _extract_bearer_token(request: Request) -> str | None:
    auth_header = request.headers.get("authorization") or ""
    if auth_header.lower().startswith("bearer "):
        token = auth_header[7:].strip()
        return token or None
    return None


async def get_current_user(request: Request) -> dict[str, Any]:
    """Derive current user exclusively from the verified session cookie."""
    token = request.cookies.get(SESSION_COOKIE_NAME)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )

    settings: Settings = request.app.state.settings
    user_id = verify_session_token(token, settings)
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired session",
        )

    db: Database = request.app.state.db
    async with db.connect() as conn:
        cursor = await conn.execute(
            """
            SELECT jellyfin_user_id, username, display_name, is_admin,
                   timezone, min_play_sec, allow_shared_blend, last_login_at
            FROM users
            WHERE jellyfin_user_id = ?
            """,
            (user_id,),
        )
        row = await cursor.fetchone()

    if row is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found",
        )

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


async def get_auth_context(request: Request) -> AuthContext:
    """Resolve auth from either Bearer API key (jw_...) or verified session cookie."""
    bearer = _extract_bearer_token(request)
    if bearer is not None:
        db: Database = request.app.state.db
        ctx = await verify_api_key(db, bearer)
        if ctx is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid, revoked, or expired API key",
            )
        return ctx

    user = await get_current_user(request)
    default_scopes = frozenset(
        {"stats:read", "blend:read", "admin"}
        if user["is_admin"]
        else {"stats:read", "blend:read"}
    )
    return AuthContext(
        user=user,
        auth_method="cookie",
        api_key_id=None,
        scopes=default_scopes,
        allowed_user_ids=(user["user_id"],),
    )


def require_scope(scope: str) -> Callable[..., Any]:
    """Dependency requiring either a matching cookie role or explicit API key scope."""

    async def _dependency(request: Request) -> AuthContext:
        ctx = await get_auth_context(request)
        if not ctx.has_scope(scope):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Missing required scope: {scope}",
            )
        return ctx

    return _dependency


async def require_admin(request: Request) -> dict[str, Any]:
    """Require an authenticated user with Jellyfin administrator privileges (cookie only)."""
    user = await get_current_user(request)
    if not user["is_admin"]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator privileges required",
        )
    return user
