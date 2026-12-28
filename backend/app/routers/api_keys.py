"""API key CRUD and metadata-only audit log endpoints (session cookie only)."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel

from app.auth import get_current_user
from app.db import Database
from app.services import api_keys

router = APIRouter(prefix="/api/keys", tags=["api-keys"])


class CreateApiKeyRequest(BaseModel):
    name: str
    scopes: list[str] | None = None
    allowed_user_ids: list[str] | None = None
    expires_at: str | None = None


@router.get("")
async def list_keys(
    request: Request,
    all: bool = Query(False),
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """List API keys owned by the current session user (admins may pass all=true)."""
    db: Database = request.app.state.db
    keys = await api_keys.list_api_keys(db, user, include_all=all)
    return {"keys": keys}


@router.get("/users")
async def list_scoping_users(
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """List Jellyfin users available for multi-user API key scoping (admin only)."""
    if not user["is_admin"]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator privileges required",
        )
    db: Database = request.app.state.db
    async with db.connect() as conn:
        rows = await (
            await conn.execute(
                """
                SELECT jellyfin_user_id, username, display_name
                FROM users
                ORDER BY display_name COLLATE NOCASE ASC
                """
            )
        ).fetchall()
    return {
        "users": [
            {
                "user_id": r["jellyfin_user_id"],
                "username": r["username"],
                "display_name": r["display_name"],
            }
            for r in rows
        ]
    }


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_key(
    payload: CreateApiKeyRequest,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Create a new scoped API key. Plaintext token is returned only once."""
    db: Database = request.app.state.db
    return await api_keys.create_api_key(
        db,
        user,
        name=payload.name,
        scopes=payload.scopes,
        allowed_user_ids=payload.allowed_user_ids,
        expires_at=payload.expires_at,
    )


@router.delete("/{key_id}")
async def revoke_key(
    key_id: int,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Revoke an existing API key (owner or admin only)."""
    db: Database = request.app.state.db
    return await api_keys.revoke_api_key(db, user, key_id)


@router.get("/{key_id}/logs")
async def get_key_logs(
    key_id: int,
    request: Request,
    limit: int = Query(100, ge=1, le=500),
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Return metadata-only audit logs for an API key (owner or admin only)."""
    db: Database = request.app.state.db
    logs = await api_keys.get_audit_logs(db, user, key_id, limit=limit)
    return {"logs": logs}
