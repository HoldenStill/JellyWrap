"""Scoped multi-user Bearer API key management and metadata-only audit logging."""

import hashlib
import json
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import HTTPException, status

from app.config import Settings
from app.db import Database

VALID_SCOPES = frozenset({"stats:read", "blend:read", "admin"})
DEFAULT_KEY_SCOPES = ["stats:read"]


@dataclass(slots=True)
class AuthContext:
    """Resolved authentication context for either session cookie or Bearer API key."""

    user: dict[str, Any]
    auth_method: str  # "cookie" or "api_key"
    api_key_id: int | None = None
    scopes: frozenset[str] = field(default_factory=frozenset)
    allowed_user_ids: tuple[str, ...] = field(default_factory=tuple)

    def has_scope(self, scope: str) -> bool:
        if self.auth_method == "cookie":
            if scope == "admin":
                return bool(self.user.get("is_admin"))
            return scope in {"stats:read", "blend:read"}
        return scope in self.scopes

    @property
    def is_wildcard_users(self) -> bool:
        return "*" in self.allowed_user_ids

    @property
    def is_multi_user(self) -> bool:
        return self.is_wildcard_users or len(self.allowed_user_ids) > 1

    def can_access_user(self, target_user_id: str) -> bool:
        if self.auth_method == "cookie":
            return target_user_id == self.user["user_id"]
        return self.is_wildcard_users or target_user_id in self.allowed_user_ids


def hash_api_key(raw_key: str) -> str:
    """Compute SHA-256 hex digest of an API key."""
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def generate_api_key() -> tuple[str, str, str]:
    """Generate a new (plaintext_key, key_prefix, key_hash) tuple."""
    secret_part = secrets.token_urlsafe(32)
    raw = f"jw_{secret_part}"
    prefix = raw[:11]  # e.g. "jw_a1b2c3d4"
    return raw, prefix, hash_api_key(raw)


def _normalize_expires_at(raw_expires: str | None) -> str | None:
    if raw_expires is None:
        return None
    val = raw_expires.strip()
    if not val:
        return None
    if val.endswith("Z"):
        dt = datetime.fromisoformat(val.replace("Z", "+00:00"))
    elif len(val) == 10 and val[4] == "-" and val[7] == "-":
        dt = datetime.fromisoformat(val).replace(
            hour=23, minute=59, second=59, tzinfo=timezone.utc
        )
    else:
        dt = datetime.fromisoformat(val)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _is_expired(expires_at: str | None) -> bool:
    if not expires_at:
        return False
    try:
        dt = datetime.fromisoformat(expires_at.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return datetime.now(timezone.utc) >= dt
    except ValueError:
        return True


def _serialize_key_row(row: Any) -> dict[str, Any]:
    return {
        "id": row["id"],
        "owner_user_id": row["owner_user_id"],
        "name": row["name"],
        "key_prefix": row["key_prefix"],
        "scopes": json.loads(row["scopes_json"]),
        "allowed_user_ids": json.loads(row["allowed_user_ids_json"]),
        "expires_at": row["expires_at"],
        "revoked_at": row["revoked_at"],
        "last_used_at": row["last_used_at"],
        "created_at": row["created_at"],
    }


def _row_to_user_dict(row: Any) -> dict[str, Any]:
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


async def create_api_key(
    db: Database,
    owner_user: dict[str, Any],
    name: str,
    scopes: list[str] | None = None,
    allowed_user_ids: list[str] | None = None,
    expires_at: str | None = None,
) -> dict[str, Any]:
    """Create a scoped, hashed API key enforcing owner privileges."""
    clean_name = name.strip()
    if not clean_name:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="API key name is required",
        )
    if len(clean_name) > 80:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="API key name must be 80 characters or fewer",
        )

    requested_scopes = list(dict.fromkeys(scopes or DEFAULT_KEY_SCOPES))
    invalid = [s for s in requested_scopes if s not in VALID_SCOPES]
    if invalid or not requested_scopes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid scopes. Allowed: {sorted(VALID_SCOPES)}",
        )
    if "admin" in requested_scopes and not owner_user["is_admin"]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only administrators can create admin-scoped API keys",
        )

    requested_users = list(
        dict.fromkeys(allowed_user_ids or [owner_user["user_id"]])
    )
    if not requested_users:
        requested_users = [owner_user["user_id"]]

    is_multi_or_other = (
        "*" in requested_users
        or len(requested_users) > 1
        or requested_users[0] != owner_user["user_id"]
    )
    if is_multi_or_other and not owner_user["is_admin"]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only administrators can create multi-user or other-user API keys",
        )

    try:
        norm_expires = _normalize_expires_at(expires_at)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid expires_at timestamp format",
        ) from exc

    if norm_expires and _is_expired(norm_expires):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="expires_at must be in the future",
        )

    raw_token, key_prefix, key_hash = generate_api_key()

    async with db.write_lock:
        async with db.connect() as conn:
            if "*" not in requested_users:
                placeholders = ",".join("?" for _ in requested_users)
                rows = await (
                    await conn.execute(
                        f"SELECT jellyfin_user_id FROM users WHERE jellyfin_user_id IN ({placeholders})",
                        requested_users,
                    )
                ).fetchall()
                found = {r["jellyfin_user_id"] for r in rows}
                missing = [u for u in requested_users if u not in found]
                if missing:
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail=f"Unknown user_id(s): {missing}",
                    )
            else:
                requested_users = ["*"]

            cur = await conn.execute(
                """
                INSERT INTO api_keys (
                    owner_user_id, name, key_prefix, key_hash,
                    scopes_json, allowed_user_ids_json, expires_at, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
                """,
                (
                    owner_user["user_id"],
                    clean_name,
                    key_prefix,
                    key_hash,
                    json.dumps(requested_scopes),
                    json.dumps(requested_users),
                    norm_expires,
                ),
            )
            key_id = int(cur.lastrowid)
            await conn.commit()

            row = await (
                await conn.execute("SELECT * FROM api_keys WHERE id = ?", (key_id,))
            ).fetchone()

    result = _serialize_key_row(row)
    result["token"] = raw_token  # Shown once on creation only
    return result


async def list_api_keys(
    db: Database, user: dict[str, Any], include_all: bool = False
) -> list[dict[str, Any]]:
    """List API keys owned by user (or all keys if admin and include_all=True)."""
    async with db.connect() as conn:
        if include_all and user["is_admin"]:
            rows = await (
                await conn.execute("SELECT * FROM api_keys ORDER BY created_at DESC, id DESC")
            ).fetchall()
        else:
            rows = await (
                await conn.execute(
                    "SELECT * FROM api_keys WHERE owner_user_id = ? ORDER BY created_at DESC, id DESC",
                    (user["user_id"],),
                )
            ).fetchall()
    return [_serialize_key_row(r) for r in rows]


async def revoke_api_key(
    db: Database, user: dict[str, Any], key_id: int
) -> dict[str, Any]:
    """Revoke an API key (owner or admin only)."""
    async with db.write_lock:
        async with db.connect() as conn:
            row = await (
                await conn.execute("SELECT * FROM api_keys WHERE id = ?", (key_id,))
            ).fetchone()
            if not row:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail="API key not found",
                )
            if row["owner_user_id"] != user["user_id"] and not user["is_admin"]:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Not authorized to revoke this API key",
                )
            await conn.execute(
                """
                UPDATE api_keys
                SET revoked_at = COALESCE(revoked_at, strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
                WHERE id = ?
                """,
                (key_id,),
            )
            await conn.commit()
            updated = await (
                await conn.execute("SELECT * FROM api_keys WHERE id = ?", (key_id,))
            ).fetchone()
    return _serialize_key_row(updated)


async def verify_api_key(db: Database, raw_token: str) -> AuthContext | None:
    """Validate a Bearer API key and return its AuthContext, or None if invalid/revoked/expired."""
    token = raw_token.strip()
    if not token.startswith("jw_"):
        return None
    key_hash = hash_api_key(token)

    async with db.connect() as conn:
        row = await (
            await conn.execute(
                """
                SELECT k.*, u.jellyfin_user_id, u.username, u.display_name, u.is_admin,
                       u.timezone, u.min_play_sec, u.allow_shared_blend, u.last_login_at
                FROM api_keys k
                JOIN users u ON u.jellyfin_user_id = k.owner_user_id
                WHERE k.key_hash = ?
                """,
                (key_hash,),
            )
        ).fetchone()

    if not row:
        return None
    if row["revoked_at"]:
        return None
    if _is_expired(row["expires_at"]):
        return None

    scopes = frozenset(json.loads(row["scopes_json"]))
    allowed = tuple(json.loads(row["allowed_user_ids_json"]))
    # Guard against stale admin scope if owner lost Jellyfin admin privileges
    if "admin" in scopes and not bool(row["is_admin"]):
        scopes = scopes - {"admin"}

    return AuthContext(
        user=_row_to_user_dict(row),
        auth_method="api_key",
        api_key_id=int(row["id"]),
        scopes=scopes,
        allowed_user_ids=allowed,
    )


async def resolve_target_user(
    db: Database, auth_ctx: AuthContext, requested_user: str | None = None
) -> dict[str, Any]:
    """Resolve the target user dict to query on behalf of, enforcing key user scope."""
    if not requested_user or not requested_user.strip():
        return auth_ctx.user

    selector = requested_user.strip()
    if selector == auth_ctx.user["user_id"] or selector.lower() == auth_ctx.user["username"].lower():
        return auth_ctx.user

    # Reject non-self access immediately for cookies or single-user keys
    if auth_ctx.auth_method == "cookie":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Session cannot query another user's data",
        )

    async with db.connect() as conn:
        row = await (
            await conn.execute(
                """
                SELECT jellyfin_user_id, username, display_name, is_admin,
                       timezone, min_play_sec, allow_shared_blend, last_login_at
                FROM users
                WHERE jellyfin_user_id = ? OR LOWER(username) = LOWER(?)
                LIMIT 1
                """,
                (selector, selector),
            )
        ).fetchone()

    if not row:
        if not auth_ctx.is_wildcard_users:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="API key is not authorized to access the requested user",
            )
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"User '{selector}' not found",
        )

    target_id = row["jellyfin_user_id"]
    if not auth_ctx.can_access_user(target_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="API key is not authorized to access the requested user",
        )
    return _row_to_user_dict(row)


async def list_accessible_users(
    db: Database, auth_ctx: AuthContext
) -> list[dict[str, Any]]:
    """Return user summaries that the current auth context is allowed to query."""
    async with db.connect() as conn:
        if auth_ctx.auth_method == "cookie":
            rows = await (
                await conn.execute(
                    """
                    SELECT jellyfin_user_id, username, display_name, timezone, allow_shared_blend
                    FROM users WHERE jellyfin_user_id = ?
                    """,
                    (auth_ctx.user["user_id"],),
                )
            ).fetchall()
        elif auth_ctx.is_wildcard_users:
            rows = await (
                await conn.execute(
                    """
                    SELECT jellyfin_user_id, username, display_name, timezone, allow_shared_blend
                    FROM users ORDER BY display_name COLLATE NOCASE ASC
                    """
                )
            ).fetchall()
        else:
            ids = list(auth_ctx.allowed_user_ids)
            if not ids:
                return []
            placeholders = ",".join("?" for _ in ids)
            rows = await (
                await conn.execute(
                    f"""
                    SELECT jellyfin_user_id, username, display_name, timezone, allow_shared_blend
                    FROM users WHERE jellyfin_user_id IN ({placeholders})
                    ORDER BY display_name COLLATE NOCASE ASC
                    """,
                    ids,
                )
            ).fetchall()

    return [
        {
            "user_id": r["jellyfin_user_id"],
            "username": r["username"],
            "display_name": r["display_name"],
            "timezone": r["timezone"],
            "allow_shared_blend": bool(r["allow_shared_blend"]),
        }
        for r in rows
    ]


async def record_audit_log(
    db: Database,
    key_id: int,
    target_user_id: str | None,
    transport: str,
    action: str,
    status_code: int,
    duration_ms: int,
    settings: Settings,
) -> None:
    """Persist metadata-only audit entry, update last_used_at, and enforce retention."""
    cutoff = (
        datetime.now(timezone.utc) - timedelta(days=max(1, settings.audit_log_retention_days))
    ).strftime("%Y-%m-%dT%H:%M:%SZ")
    max_per_key = max(1, settings.audit_log_max_per_key)

    async with db.write_lock:
        async with db.connect() as conn:
            await conn.execute(
                """
                INSERT INTO api_audit_log (
                    key_id, target_user_id, transport, action,
                    status_code, duration_ms, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
                """,
                (
                    key_id,
                    target_user_id,
                    transport,
                    action[:120],
                    int(status_code),
                    max(0, int(duration_ms)),
                ),
            )
            await conn.execute(
                """
                UPDATE api_keys
                SET last_used_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
                WHERE id = ?
                """,
                (key_id,),
            )
            # Prune old entries beyond retention days
            await conn.execute(
                "DELETE FROM api_audit_log WHERE created_at < ?",
                (cutoff,),
            )
            # Prune excess entries per key
            await conn.execute(
                """
                DELETE FROM api_audit_log
                WHERE key_id = ?
                  AND id NOT IN (
                      SELECT id FROM api_audit_log
                      WHERE key_id = ?
                      ORDER BY id DESC
                      LIMIT ?
                  )
                """,
                (key_id, key_id, max_per_key),
            )
            await conn.commit()


async def get_audit_logs(
    db: Database, user: dict[str, Any], key_id: int, limit: int = 100
) -> list[dict[str, Any]]:
    """Fetch metadata-only audit log entries for an API key (owner or admin only)."""
    capped_limit = max(1, min(500, limit))
    async with db.connect() as conn:
        key_row = await (
            await conn.execute(
                "SELECT owner_user_id FROM api_keys WHERE id = ?", (key_id,)
            )
        ).fetchone()
        if not key_row:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="API key not found",
            )
        if key_row["owner_user_id"] != user["user_id"] and not user["is_admin"]:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Not authorized to view logs for this API key",
            )

        rows = await (
            await conn.execute(
                """
                SELECT id, key_id, target_user_id, transport, action,
                       status_code, duration_ms, created_at
                FROM api_audit_log
                WHERE key_id = ?
                ORDER BY id DESC
                LIMIT ?
                """,
                (key_id, capped_limit),
            )
        ).fetchall()

    return [
        {
            "id": r["id"],
            "key_id": r["key_id"],
            "target_user_id": r["target_user_id"],
            "transport": r["transport"],
            "action": r["action"],
            "status_code": r["status_code"],
            "duration_ms": r["duration_ms"],
            "created_at": r["created_at"],
        }
        for r in rows
    ]
