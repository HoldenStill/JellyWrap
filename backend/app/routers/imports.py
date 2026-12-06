"""Last.fm CSV import endpoints scoped strictly to authenticated user."""

from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile, status

from app.auth import get_current_user
from app.db import Database
from app.services.lastfm_import import process_lastfm_import

router = APIRouter(prefix="/api/imports", tags=["imports"])


async def _read_csv_upload(file: UploadFile) -> str:
    raw = await file.read()
    if not raw:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded CSV file is empty",
        )
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("latin-1")


@router.post("/lastfm/preview")
async def preview_lastfm(
    request: Request,
    file: UploadFile = File(...),
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Dry-run preview of Last.fm CSV import for the current user."""
    csv_text = await _read_csv_upload(file)
    db: Database = request.app.state.db
    return await process_lastfm_import(db, user["user_id"], csv_text, commit=False)


@router.post("/lastfm/commit")
async def commit_lastfm(
    request: Request,
    file: UploadFile = File(...),
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Commit deduplicated Last.fm CSV plays for the current user."""
    csv_text = await _read_csv_upload(file)
    db: Database = request.app.state.db
    return await process_lastfm_import(db, user["user_id"], csv_text, commit=True)
