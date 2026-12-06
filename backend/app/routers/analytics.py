"""Analytics REST endpoints scoped strictly to authenticated session user."""

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from app.auth import get_current_user
from app.db import Database
from app.services import analytics

router = APIRouter(prefix="/api/analytics", tags=["analytics"])


@router.get("/overview")
async def overview(
    request: Request,
    range: str = Query("30d"),
    start: str | None = Query(None),
    end: str | None = Query(None),
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    start_utc, end_utc = analytics.resolve_date_range(
        range, user["timezone"], start, end
    )
    db: Database = request.app.state.db
    return await analytics.get_overview(
        db, user["user_id"], user["timezone"], start_utc, end_utc
    )


@router.get("/top")
async def top_items(
    request: Request,
    kind: str = Query("artists", pattern="^(artists|albums|tracks)$"),
    sort: str = Query("minutes", pattern="^(minutes|plays)$"),
    limit: int = Query(20, ge=1, le=100),
    range: str = Query("30d"),
    start: str | None = Query(None),
    end: str | None = Query(None),
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    start_utc, end_utc = analytics.resolve_date_range(
        range, user["timezone"], start, end
    )
    db: Database = request.app.state.db
    items = await analytics.get_top_items(
        db, user["user_id"], kind, sort, limit, start_utc, end_utc
    )
    return {"kind": kind, "sort": sort, "items": items}


@router.get("/artist/{artist_id}")
async def artist_detail(
    artist_id: int,
    request: Request,
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    db: Database = request.app.state.db
    detail = await analytics.get_artist_detail(
        db, user["user_id"], artist_id, user["timezone"]
    )
    if detail is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Artist not found"
        )
    return detail


@router.get("/heatmap")
async def heatmap(
    request: Request,
    range: str = Query("30d"),
    start: str | None = Query(None),
    end: str | None = Query(None),
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    start_utc, end_utc = analytics.resolve_date_range(
        range, user["timezone"], start, end
    )
    db: Database = request.app.state.db
    matrix = await analytics.get_heatmap(
        db, user["user_id"], user["timezone"], start_utc, end_utc
    )
    return {"timezone": user["timezone"], "matrix": matrix}


@router.get("/vibes")
async def vibes(
    request: Request,
    range: str = Query("30d"),
    start: str | None = Query(None),
    end: str | None = Query(None),
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    start_utc, end_utc = analytics.resolve_date_range(
        range, user["timezone"], start, end
    )
    db: Database = request.app.state.db
    return await analytics.get_vibe_evolution(
        db, user["user_id"], user["timezone"], start_utc, end_utc
    )


@router.get("/devices")
async def devices(
    request: Request,
    range: str = Query("30d"),
    start: str | None = Query(None),
    end: str | None = Query(None),
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    start_utc, end_utc = analytics.resolve_date_range(
        range, user["timezone"], start, end
    )
    db: Database = request.app.state.db
    return {
        "devices": await analytics.get_devices(
            db, user["user_id"], start_utc, end_utc
        )
    }


@router.get("/binges")
async def binges(
    request: Request,
    range: str = Query("30d"),
    start: str | None = Query(None),
    end: str | None = Query(None),
    user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    start_utc, end_utc = analytics.resolve_date_range(
        range, user["timezone"], start, end
    )
    db: Database = request.app.state.db
    return {
        "binges": await analytics.get_binges(
            db, user["user_id"], start_utc, end_utc
        )
    }
