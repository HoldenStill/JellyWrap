"""Analytics REST endpoints scoped to session user or Bearer API key."""

import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from app.auth import require_scope
from app.db import Database
from app.services import analytics, api_keys

router = APIRouter(prefix="/api/analytics", tags=["analytics"])


async def _audit(
    request: Request,
    auth_ctx: api_keys.AuthContext,
    target_user_id: str,
    action: str,
    status_code: int,
    started_at: float,
) -> None:
    if auth_ctx.api_key_id is not None:
        await api_keys.record_audit_log(
            request.app.state.db,
            key_id=auth_ctx.api_key_id,
            target_user_id=target_user_id,
            transport="rest",
            action=action,
            status_code=status_code,
            duration_ms=int((time.perf_counter() - started_at) * 1000),
            settings=request.app.state.settings,
        )


@router.get("/overview")
async def overview(
    request: Request,
    range: str = Query("30d"),
    start: str | None = Query(None),
    end: str | None = Query(None),
    timezone: str | None = Query(None),
    min_play_sec: int | None = Query(None, ge=0),
    user: str | None = Query(None),
    auth_ctx: api_keys.AuthContext = Depends(require_scope("stats:read")),
) -> dict[str, Any]:
    started = time.perf_counter()
    db: Database = request.app.state.db
    target = await api_keys.resolve_target_user(db, auth_ctx, user)
    tz_name = timezone or target["timezone"]
    start_utc, end_utc = analytics.resolve_date_range(range, tz_name, start, end)
    res = await analytics.get_overview(
        db, target["user_id"], tz_name, start_utc, end_utc, min_play_sec=min_play_sec
    )
    await _audit(request, auth_ctx, target["user_id"], "GET /api/analytics/overview", 200, started)
    return res


@router.get("/top")
async def top_items(
    request: Request,
    kind: str = Query("artists", pattern="^(artists|albums|tracks)$"),
    sort: str = Query("minutes", pattern="^(minutes|plays)$"),
    limit: int = Query(20, ge=1, le=200),
    offset: int = Query(0, ge=0),
    range: str = Query("30d"),
    start: str | None = Query(None),
    end: str | None = Query(None),
    timezone: str | None = Query(None),
    min_play_sec: int | None = Query(None, ge=0),
    include_orphaned: bool = Query(True),
    user: str | None = Query(None),
    auth_ctx: api_keys.AuthContext = Depends(require_scope("stats:read")),
) -> dict[str, Any]:
    started = time.perf_counter()
    db: Database = request.app.state.db
    target = await api_keys.resolve_target_user(db, auth_ctx, user)
    tz_name = timezone or target["timezone"]
    start_utc, end_utc = analytics.resolve_date_range(range, tz_name, start, end)
    items = await analytics.get_top_items(
        db,
        target["user_id"],
        kind,
        sort,
        limit,
        start_utc,
        end_utc,
        offset=offset,
        min_play_sec=min_play_sec,
        include_orphaned=include_orphaned,
    )
    await _audit(request, auth_ctx, target["user_id"], "GET /api/analytics/top", 200, started)
    return {"kind": kind, "sort": sort, "items": items}


@router.get("/artist/{artist_id}")
async def artist_detail(
    artist_id: int,
    request: Request,
    timezone: str | None = Query(None),
    user: str | None = Query(None),
    auth_ctx: api_keys.AuthContext = Depends(require_scope("stats:read")),
) -> dict[str, Any]:
    started = time.perf_counter()
    db: Database = request.app.state.db
    target = await api_keys.resolve_target_user(db, auth_ctx, user)
    detail = await analytics.get_artist_detail(
        db, target["user_id"], artist_id, timezone or target["timezone"]
    )
    if detail is None:
        await _audit(
            request, auth_ctx, target["user_id"], "GET /api/analytics/artist/{id}", 404, started
        )
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Artist not found"
        )
    await _audit(
        request, auth_ctx, target["user_id"], "GET /api/analytics/artist/{id}", 200, started
    )
    return detail


@router.get("/album")
async def album_detail(
    request: Request,
    album_name: str = Query(...),
    artist_id: int | None = Query(None),
    include_timeline: bool = Query(True),
    timezone: str | None = Query(None),
    user: str | None = Query(None),
    auth_ctx: api_keys.AuthContext = Depends(require_scope("stats:read")),
) -> dict[str, Any]:
    started = time.perf_counter()
    db: Database = request.app.state.db
    target = await api_keys.resolve_target_user(db, auth_ctx, user)
    detail = await analytics.get_album_detail(
        db,
        target["user_id"],
        album_name,
        timezone or target["timezone"],
        artist_id=artist_id,
        include_timeline=include_timeline,
    )
    if detail is None:
        await _audit(request, auth_ctx, target["user_id"], "GET /api/analytics/album", 404, started)
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Album not found"
        )
    await _audit(request, auth_ctx, target["user_id"], "GET /api/analytics/album", 200, started)
    return detail


@router.get("/heatmap")
async def heatmap(
    request: Request,
    range: str = Query("30d"),
    start: str | None = Query(None),
    end: str | None = Query(None),
    timezone: str | None = Query(None),
    user: str | None = Query(None),
    auth_ctx: api_keys.AuthContext = Depends(require_scope("stats:read")),
) -> dict[str, Any]:
    started = time.perf_counter()
    db: Database = request.app.state.db
    target = await api_keys.resolve_target_user(db, auth_ctx, user)
    tz_name = timezone or target["timezone"]
    start_utc, end_utc = analytics.resolve_date_range(range, tz_name, start, end)
    matrix = await analytics.get_heatmap(db, target["user_id"], tz_name, start_utc, end_utc)
    await _audit(request, auth_ctx, target["user_id"], "GET /api/analytics/heatmap", 200, started)
    return {"timezone": tz_name, "matrix": matrix}


@router.get("/vibes")
async def vibes(
    request: Request,
    range: str = Query("30d"),
    start: str | None = Query(None),
    end: str | None = Query(None),
    timezone: str | None = Query(None),
    user: str | None = Query(None),
    auth_ctx: api_keys.AuthContext = Depends(require_scope("stats:read")),
) -> dict[str, Any]:
    started = time.perf_counter()
    db: Database = request.app.state.db
    target = await api_keys.resolve_target_user(db, auth_ctx, user)
    tz_name = timezone or target["timezone"]
    start_utc, end_utc = analytics.resolve_date_range(range, tz_name, start, end)
    res = await analytics.get_vibe_evolution(db, target["user_id"], tz_name, start_utc, end_utc)
    await _audit(request, auth_ctx, target["user_id"], "GET /api/analytics/vibes", 200, started)
    return res


@router.get("/devices")
async def devices(
    request: Request,
    range: str = Query("30d"),
    start: str | None = Query(None),
    end: str | None = Query(None),
    timezone: str | None = Query(None),
    user: str | None = Query(None),
    auth_ctx: api_keys.AuthContext = Depends(require_scope("stats:read")),
) -> dict[str, Any]:
    started = time.perf_counter()
    db: Database = request.app.state.db
    target = await api_keys.resolve_target_user(db, auth_ctx, user)
    tz_name = timezone or target["timezone"]
    start_utc, end_utc = analytics.resolve_date_range(range, tz_name, start, end)
    res = {"devices": await analytics.get_devices(db, target["user_id"], start_utc, end_utc)}
    await _audit(request, auth_ctx, target["user_id"], "GET /api/analytics/devices", 200, started)
    return res


@router.get("/binges")
async def binges(
    request: Request,
    range: str = Query("30d"),
    start: str | None = Query(None),
    end: str | None = Query(None),
    timezone: str | None = Query(None),
    user: str | None = Query(None),
    auth_ctx: api_keys.AuthContext = Depends(require_scope("stats:read")),
) -> dict[str, Any]:
    started = time.perf_counter()
    db: Database = request.app.state.db
    target = await api_keys.resolve_target_user(db, auth_ctx, user)
    tz_name = timezone or target["timezone"]
    start_utc, end_utc = analytics.resolve_date_range(range, tz_name, start, end)
    res = {"binges": await analytics.get_binges(db, target["user_id"], start_utc, end_utc)}
    await _audit(request, auth_ctx, target["user_id"], "GET /api/analytics/binges", 200, started)
    return res
