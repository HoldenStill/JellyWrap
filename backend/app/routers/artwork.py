"""Artwork proxy endpoint (never exposes Jellyfin admin API key)."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from app.auth import get_current_user
from app.config import Settings
from app.services.artwork import get_or_fetch_artwork
from app.services.jellyfin_client import JellyfinClient

router = APIRouter(prefix="/api/art", tags=["artwork"])


@router.get("/{cache_key}")
async def get_artwork(
    cache_key: str,
    request: Request,
    _user: dict[str, Any] = Depends(get_current_user),
) -> Response:
    """Serve cached album/artist artwork, fetching via backend admin key on miss."""
    settings: Settings = request.app.state.settings
    jf_client: JellyfinClient = request.app.state.jellyfin_client
    result = await get_or_fetch_artwork(cache_key, settings.art_cache_dir, jf_client)
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Artwork not found",
        )
    data, media_type = result
    return Response(
        content=data,
        media_type=media_type,
        headers={"Cache-Control": "public, max-age=86400"},
    )
