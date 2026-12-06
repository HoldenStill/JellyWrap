"""Authenticated audio preview proxy endpoint with Range header support."""

from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse

from app.auth import get_current_user
from app.db import Database
from app.services.jellyfin_client import JellyfinClient

router = APIRouter(prefix="/api/audio", tags=["audio"])


@router.get("/{track_id}/preview")
async def stream_audio_preview(
    track_id: int,
    request: Request,
    _user: dict[str, Any] = Depends(get_current_user),
) -> StreamingResponse:
    """Proxy an audio stream from Jellyfin for a track (with Range support)."""
    db: Database = request.app.state.db
    async with db.connect() as conn:
        row = await (
            await conn.execute(
                "SELECT jellyfin_item_id, is_orphaned FROM tracks WHERE id = ?",
                (track_id,),
            )
        ).fetchone()

    if not row or not row["jellyfin_item_id"]:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Audio preview unavailable for this track",
        )

    jf_client: JellyfinClient = request.app.state.jellyfin_client
    range_header = request.headers.get("range")
    client, resp = await jf_client.open_audio_stream(
        row["jellyfin_item_id"], range_header=range_header
    )

    if resp.status_code >= 400:
        await resp.aclose()
        await client.aclose()
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND
            if resp.status_code == 404
            else status.HTTP_502_BAD_GATEWAY,
            detail="Jellyfin audio stream unavailable",
        )

    forward_headers: dict[str, str] = {}
    for h in ("content-range", "accept-ranges", "content-length"):
        val = resp.headers.get(h)
        if val:
            forward_headers[h] = val

    media_type = resp.headers.get("content-type", "audio/mpeg")

    async def _iter_chunks() -> AsyncIterator[bytes]:
        try:
            async for chunk in resp.aiter_bytes(chunk_size=65536):
                yield chunk
        finally:
            await resp.aclose()
            await client.aclose()

    return StreamingResponse(
        _iter_chunks(),
        status_code=resp.status_code,
        media_type=media_type,
        headers=forward_headers,
    )
