"""Agent-ready composable discovery REST endpoints (cookie or Bearer API key)."""

import time
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel

from app.auth import require_scope
from app.db import Database
from app.services import api_keys, discovery
from app.services.id_resolver import resolve_missing_ids

router = APIRouter(prefix="/api/discovery", tags=["discovery"])


class ResolveIdsRequest(BaseModel):
    artist_ids: list[int] | None = None
    track_ids: list[int] | None = None
    album_names: list[str] | None = None
    max_lookups: int = 25


async def _audit_if_api_key(
    request: Request,
    auth_ctx: api_keys.AuthContext,
    target_user_id: str | None,
    action: str,
    status_code: int,
    started_at: float,
) -> None:
    if auth_ctx.api_key_id is not None:
        elapsed_ms = int((time.perf_counter() - started_at) * 1000)
        await api_keys.record_audit_log(
            request.app.state.db,
            key_id=auth_ctx.api_key_id,
            target_user_id=target_user_id,
            transport="rest",
            action=action,
            status_code=status_code,
            duration_ms=elapsed_ms,
            settings=request.app.state.settings,
        )


@router.get("/users")
async def accessible_users(
    request: Request,
    auth_ctx: api_keys.AuthContext = Depends(require_scope("stats:read")),
) -> dict[str, Any]:
    """List users accessible to the current session or Bearer API key."""
    started = time.perf_counter()
    db: Database = request.app.state.db
    users = await api_keys.list_accessible_users(db, auth_ctx)
    await _audit_if_api_key(request, auth_ctx, None, "GET /api/discovery/users", 200, started)
    return {"users": users}


@router.get("/tracks")
async def search_tracks_endpoint(
    request: Request,
    query: str | None = Query(None),
    moods: list[str] | None = Query(None),
    match_mode: str = Query("any", pattern="^(any|all)$"),
    subgenres: list[str] | None = Query(None),
    genres: list[str] | None = Query(None),
    energy_min: int | None = Query(None, ge=1, le=5),
    energy_max: int | None = Query(None, ge=1, le=5),
    valence_min: int | None = Query(None, ge=1, le=5),
    valence_max: int | None = Query(None, ge=1, le=5),
    year_min: int | None = Query(None),
    year_max: int | None = Query(None),
    artist_ids: list[int] | None = Query(None),
    artist_names: list[str] | None = Query(None),
    exclude_artists: list[str] | None = Query(None),
    min_plays: int | None = Query(None, ge=0),
    max_plays: int | None = Query(None, ge=0),
    max_skip_rate: float | None = Query(None, ge=0.0, le=1.0),
    min_completion_ratio: float | None = Query(None, ge=0.0, le=1.0),
    time_of_day: str | None = Query(None, pattern="^(morning|afternoon|evening|night)$"),
    not_played_since_days: int | None = Query(None, ge=0),
    played_within_days: int | None = Query(None, ge=0),
    include_orphaned: bool = Query(True),
    min_play_sec: int | None = Query(None, ge=0),
    range: str = Query("all"),
    start: str | None = Query(None),
    end: str | None = Query(None),
    timezone: str | None = Query(None),
    sort_by: str = Query(
        "plays",
        pattern="^(minutes|plays|skip_rate|completion_ratio|last_played|first_played|energy|valence|random)$",
    ),
    sort_dir: str = Query("desc", pattern="^(asc|desc)$"),
    limit: int = Query(25, ge=1, le=200),
    offset: int = Query(0, ge=0),
    detail_level: str = Query("compact", pattern="^(compact|full)$"),
    include_vibes: bool = Query(True),
    include_behavior: bool = Query(True),
    resolve_missing_ids: bool = Query(False),
    user: str | None = Query(None),
    auth_ctx: api_keys.AuthContext = Depends(require_scope("stats:read")),
) -> dict[str, Any]:
    started = time.perf_counter()
    db: Database = request.app.state.db
    target = await api_keys.resolve_target_user(db, auth_ctx, user)
    res = await discovery.search_tracks(
        db,
        target["user_id"],
        timezone or target["timezone"],
        jf_client=request.app.state.jellyfin_client if resolve_missing_ids else None,
        query=query,
        moods=moods,
        match_mode=match_mode,
        subgenres=subgenres,
        genres=genres,
        energy_min=energy_min,
        energy_max=energy_max,
        valence_min=valence_min,
        valence_max=valence_max,
        year_min=year_min,
        year_max=year_max,
        artist_ids=artist_ids,
        artist_names=artist_names,
        exclude_artists=exclude_artists,
        min_plays=min_plays,
        max_plays=max_plays,
        max_skip_rate=max_skip_rate,
        min_completion_ratio=min_completion_ratio,
        time_of_day=time_of_day,
        not_played_since_days=not_played_since_days,
        played_within_days=played_within_days,
        include_orphaned=include_orphaned,
        min_play_sec=min_play_sec,
        range_key=range,
        start=start,
        end=end,
        sort_by=sort_by,
        sort_dir=sort_dir,
        limit=limit,
        offset=offset,
        detail_level=detail_level,
        include_vibes=include_vibes,
        include_behavior=include_behavior,
        resolve_missing=resolve_missing_ids,
    )
    await _audit_if_api_key(
        request, auth_ctx, target["user_id"], "GET /api/discovery/tracks", 200, started
    )
    return res


@router.get("/forgotten-favorites")
async def forgotten_favorites_endpoint(
    request: Request,
    not_played_since_days: int = Query(60, ge=0),
    min_plays: int = Query(3, ge=1),
    max_skip_rate: float = Query(0.4, ge=0.0, le=1.0),
    moods: list[str] | None = Query(None),
    energy_min: int | None = Query(None, ge=1, le=5),
    energy_max: int | None = Query(None, ge=1, le=5),
    sort_by: str = Query("plays", pattern="^(plays|minutes|completion_ratio|last_played)$"),
    limit: int = Query(25, ge=1, le=200),
    offset: int = Query(0, ge=0),
    detail_level: str = Query("compact", pattern="^(compact|full)$"),
    user: str | None = Query(None),
    auth_ctx: api_keys.AuthContext = Depends(require_scope("stats:read")),
) -> dict[str, Any]:
    started = time.perf_counter()
    db: Database = request.app.state.db
    target = await api_keys.resolve_target_user(db, auth_ctx, user)
    res = await discovery.search_tracks(
        db,
        target["user_id"],
        target["timezone"],
        moods=moods,
        energy_min=energy_min,
        energy_max=energy_max,
        min_plays=min_plays,
        max_skip_rate=max_skip_rate,
        not_played_since_days=not_played_since_days,
        sort_by=sort_by,
        sort_dir="desc",
        limit=limit,
        offset=offset,
        detail_level=detail_level,
    )
    await _audit_if_api_key(
        request,
        auth_ctx,
        target["user_id"],
        "GET /api/discovery/forgotten-favorites",
        200,
        started,
    )
    return res


@router.get("/recent-plays")
async def recent_plays_endpoint(
    request: Request,
    limit: int = Query(25, ge=1, le=200),
    offset: int = Query(0, ge=0),
    include_skipped: bool = Query(True),
    range: str = Query("all"),
    start: str | None = Query(None),
    end: str | None = Query(None),
    timezone: str | None = Query(None),
    user: str | None = Query(None),
    auth_ctx: api_keys.AuthContext = Depends(require_scope("stats:read")),
) -> dict[str, Any]:
    started = time.perf_counter()
    db: Database = request.app.state.db
    target = await api_keys.resolve_target_user(db, auth_ctx, user)
    res = await discovery.get_recent_plays(
        db,
        target["user_id"],
        timezone or target["timezone"],
        limit=limit,
        offset=offset,
        include_skipped=include_skipped,
        range_key=range,
        start=start,
        end=end,
    )
    await _audit_if_api_key(
        request, auth_ctx, target["user_id"], "GET /api/discovery/recent-plays", 200, started
    )
    return res


@router.get("/lyrics")
async def lyrics_batch_endpoint(
    request: Request,
    track_ids: list[int] = Query(...),
    max_lines_per_track: int = Query(20, ge=1, le=100),
    auth_ctx: api_keys.AuthContext = Depends(require_scope("stats:read")),
) -> dict[str, Any]:
    started = time.perf_counter()
    db: Database = request.app.state.db
    res = await discovery.fetch_lyrics_batch(
        db,
        request.app.state.jellyfin_client,
        track_ids=track_ids,
        max_lines_per_track=max_lines_per_track,
    )
    await _audit_if_api_key(
        request, auth_ctx, auth_ctx.user["user_id"], "GET /api/discovery/lyrics", 200, started
    )
    return res


@router.post("/resolve-ids")
async def resolve_ids_endpoint(
    payload: ResolveIdsRequest,
    request: Request,
    auth_ctx: api_keys.AuthContext = Depends(require_scope("stats:read")),
) -> dict[str, Any]:
    started = time.perf_counter()
    db: Database = request.app.state.db
    res = await resolve_missing_ids(
        db,
        request.app.state.jellyfin_client,
        artist_ids=payload.artist_ids,
        track_ids=payload.track_ids,
        album_names=payload.album_names,
        max_lookups=payload.max_lookups,
    )
    await _audit_if_api_key(
        request, auth_ctx, auth_ctx.user["user_id"], "POST /api/discovery/resolve-ids", 200, started
    )
    return res
