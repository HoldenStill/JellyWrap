"""In-process stateless Streamable HTTP MCP server for JellyWrap."""

import contextvars
import json
import time
from collections.abc import Awaitable, Callable
from typing import Any

from fastapi import HTTPException
from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from mcp.server.transport_security import TransportSecuritySettings
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.config import Settings
from app.db import Database
from app.services import analytics, api_keys, blend, discovery, wrapped
from app.services.id_resolver import resolve_missing_ids
from app.services.jellyfin_client import JellyfinClient
from app.services.openrouter import tag_untagged_artists
from app.services.sync_worker import SyncWorker

_current_auth: contextvars.ContextVar[api_keys.AuthContext | None] = (
    contextvars.ContextVar("jellywrap_mcp_auth", default=None)
)


def _extract_bearer(headers: Any) -> str | None:
    if not headers:
        return None
    for k, v in headers.items():
        if str(k).lower() == "authorization" and str(v).lower().startswith("bearer "):
            token = str(v)[7:].strip()
            return token or None
    return None


class MCPBearerAuthMiddleware:
    """ASGI guard rejecting missing/invalid/revoked/expired Bearer API keys before MCP dispatch."""

    def __init__(self, app: ASGIApp, db: Database) -> None:
        self.app = app
        self.db = db

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        # Extract Authorization header
        raw_token: str | None = None
        for k, v in scope.get("headers") or []:
            if k.lower() == b"authorization":
                val = v.decode("latin-1")
                if val.lower().startswith("bearer "):
                    raw_token = val[7:].strip() or None
                break

        if not raw_token:
            resp = JSONResponse(
                {"error": "Authorization: Bearer jw_... API key required"},
                status_code=401,
            )
            await resp(scope, receive, send)
            return

        auth_ctx = await api_keys.verify_api_key(self.db, raw_token)
        if auth_ctx is None:
            resp = JSONResponse(
                {"error": "Invalid, revoked, or expired API key"},
                status_code=401,
            )
            await resp(scope, receive, send)
            return

        # Normalize empty path (from POST /mcp mounted at /mcp) to "/" so Starlette matches cleanly
        path = scope.get("path", "")
        new_scope = scope
        if path == "":
            new_scope = dict(scope)
            new_scope["path"] = "/"

        token_var = _current_auth.set(auth_ctx)
        try:
            await self.app(new_scope, receive, send)
        finally:
            _current_auth.reset(token_var)


def create_mcp_server(
    *,
    db: Database,
    settings: Settings,
    get_jf_client: Callable[[], JellyfinClient],
    get_sync_worker: Callable[[], SyncWorker],
) -> tuple[MCPServer, ASGIApp]:
    """Create the stateless Streamable HTTP MCPServer and its Bearer-guarded ASGI app."""
    mcp = MCPServer(
        name="JellyWrap",
        title="JellyWrap Music Analytics",
        description=(
            "Read-only Jellyfin listening history, behavioral metrics, artist vibe tags, "
            "lyrics, and discovery tools. Returns real Jellyfin IDs for composing with a "
            "separate Jellyfin MCP to build playlists or organize music."
        ),
        instructions=(
            "Use list_accessible_users first if your API key covers multiple users. "
            "All track/album/artist tools return jellyfin_item_id, jellyfin_album_id, "
            "jellyfin_artist_id, and musicbrainz_id when available. "
            "Use detail_level='compact' when scanning large lists and 'full' when inspecting favorites."
        ),
        version="0.1.0",
    )

    async def _require_auth(ctx: Context | None, scope: str) -> api_keys.AuthContext:
        auth_ctx = _current_auth.get()
        if auth_ctx is None and ctx is not None:
            bearer = _extract_bearer(ctx.headers)
            if bearer:
                auth_ctx = await api_keys.verify_api_key(db, bearer)
        if auth_ctx is None:
            raise ValueError("Unauthorized: valid Bearer API key required")
        if not auth_ctx.has_scope(scope):
            raise ValueError(f"Forbidden: API key is missing required scope '{scope}'")
        return auth_ctx

    async def _run_audited(
        tool_name: str,
        required_scope: str,
        ctx: Context | None,
        fn: Callable[[api_keys.AuthContext], Awaitable[tuple[str | None, Any]]],
    ) -> dict[str, Any]:
        started = time.perf_counter()
        auth_ctx: api_keys.AuthContext | None = None
        target_uid: str | None = None
        try:
            auth_ctx = await _require_auth(ctx, required_scope)
            target_uid, result = await fn(auth_ctx)
            if auth_ctx.api_key_id is not None:
                await api_keys.record_audit_log(
                    db,
                    key_id=auth_ctx.api_key_id,
                    target_user_id=target_uid,
                    transport="mcp",
                    action=tool_name,
                    status_code=200,
                    duration_ms=int((time.perf_counter() - started) * 1000),
                    settings=settings,
                )
            return result
        except HTTPException as exc:
            if auth_ctx and auth_ctx.api_key_id is not None:
                await api_keys.record_audit_log(
                    db,
                    key_id=auth_ctx.api_key_id,
                    target_user_id=target_uid,
                    transport="mcp",
                    action=tool_name,
                    status_code=exc.status_code,
                    duration_ms=int((time.perf_counter() - started) * 1000),
                    settings=settings,
                )
            raise ValueError(str(exc.detail)) from exc
        except ValueError:
            if auth_ctx and auth_ctx.api_key_id is not None:
                await api_keys.record_audit_log(
                    db,
                    key_id=auth_ctx.api_key_id,
                    target_user_id=target_uid,
                    transport="mcp",
                    action=tool_name,
                    status_code=403,
                    duration_ms=int((time.perf_counter() - started) * 1000),
                    settings=settings,
                )
            raise

    @mcp.tool()
    async def list_accessible_users(ctx: Context) -> dict[str, Any]:
        """List users that the current API key is authorized to query."""

        async def _impl(auth_ctx: api_keys.AuthContext) -> tuple[str | None, Any]:
            users = await api_keys.list_accessible_users(db, auth_ctx)
            return None, {"users": users, "multi_user": auth_ctx.is_multi_user}

        return await _run_audited("list_accessible_users", "stats:read", ctx, _impl)

    @mcp.tool()
    async def get_listening_overview(
        ctx: Context,
        range: str = "30d",
        start: str | None = None,
        end: str | None = None,
        timezone: str | None = None,
        min_play_sec: int | None = None,
        user: str | None = None,
    ) -> dict[str, Any]:
        """Get KPI listening summary (minutes, plays, unique artists/tracks, streaks, discovery rate)."""

        async def _impl(auth_ctx: api_keys.AuthContext) -> tuple[str | None, Any]:
            target = await api_keys.resolve_target_user(db, auth_ctx, user)
            tz_name = timezone or target["timezone"]
            start_utc, end_utc = analytics.resolve_date_range(range, tz_name, start, end)
            data = await analytics.get_overview(
                db, target["user_id"], tz_name, start_utc, end_utc, min_play_sec=min_play_sec
            )
            return target["user_id"], {"user": target["username"], "range": range, **data}

        return await _run_audited("get_listening_overview", "stats:read", ctx, _impl)

    @mcp.tool()
    async def get_top_items(
        ctx: Context,
        kind: str = "tracks",
        sort_by: str = "minutes",
        limit: int = 20,
        offset: int = 0,
        range: str = "30d",
        start: str | None = None,
        end: str | None = None,
        timezone: str | None = None,
        min_play_sec: int | None = None,
        include_orphaned: bool = True,
        user: str | None = None,
    ) -> dict[str, Any]:
        """Get ranked top artists, albums, or tracks (with Jellyfin & MusicBrainz IDs).

        kind: 'artists', 'albums', or 'tracks'. sort_by: 'minutes' or 'plays'. limit max: 200.
        """

        async def _impl(auth_ctx: api_keys.AuthContext) -> tuple[str | None, Any]:
            target = await api_keys.resolve_target_user(db, auth_ctx, user)
            tz_name = timezone or target["timezone"]
            start_utc, end_utc = analytics.resolve_date_range(range, tz_name, start, end)
            capped = max(1, min(200, int(limit)))
            safe_kind = kind if kind in ("artists", "albums", "tracks") else "tracks"
            safe_sort = sort_by if sort_by in ("minutes", "plays") else "minutes"
            items = await analytics.get_top_items(
                db,
                target["user_id"],
                safe_kind,
                safe_sort,
                capped,
                start_utc,
                end_utc,
                offset=offset,
                min_play_sec=min_play_sec,
                include_orphaned=include_orphaned,
            )
            return target["user_id"], {
                "user": target["username"],
                "kind": safe_kind,
                "sort_by": safe_sort,
                "items": items,
            }

        return await _run_audited("get_top_items", "stats:read", ctx, _impl)

    @mcp.tool()
    async def get_artist_detail(
        ctx: Context,
        artist_id: int | None = None,
        artist_name: str | None = None,
        timezone: str | None = None,
        include_timeline: bool = True,
        user: str | None = None,
    ) -> dict[str, Any]:
        """Get detailed stats, vibes, Jellyfin/MusicBrainz IDs, top tracks, and timeline for an artist."""

        async def _impl(auth_ctx: api_keys.AuthContext) -> tuple[str | None, Any]:
            target = await api_keys.resolve_target_user(db, auth_ctx, user)
            resolved_id = artist_id
            if resolved_id is None and artist_name:
                async with db.connect() as conn:
                    row = await (
                        await conn.execute(
                            "SELECT id FROM artists WHERE LOWER(name) = LOWER(?) OR name LIKE ? LIMIT 1",
                            (artist_name.strip(), f"%{artist_name.strip()}%"),
                        )
                    ).fetchone()
                    if row:
                        resolved_id = int(row["id"])
            if resolved_id is None:
                raise HTTPException(status_code=404, detail="Artist not found")
            detail = await analytics.get_artist_detail(
                db, target["user_id"], resolved_id, timezone or target["timezone"]
            )
            if detail is None:
                raise HTTPException(status_code=404, detail="Artist not found")
            if not include_timeline:
                detail["timeline"] = []
            return target["user_id"], detail

        return await _run_audited("get_artist_detail", "stats:read", ctx, _impl)

    @mcp.tool()
    async def get_album_detail(
        ctx: Context,
        album_name: str,
        artist_id: int | None = None,
        include_timeline: bool = True,
        timezone: str | None = None,
        user: str | None = None,
    ) -> dict[str, Any]:
        """Get album stats, track breakdown with Jellyfin IDs, and optional timeline."""

        async def _impl(auth_ctx: api_keys.AuthContext) -> tuple[str | None, Any]:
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
                raise HTTPException(status_code=404, detail="Album not found")
            return target["user_id"], detail

        return await _run_audited("get_album_detail", "stats:read", ctx, _impl)

    @mcp.tool()
    async def get_listening_habits(
        ctx: Context,
        range: str = "30d",
        start: str | None = None,
        end: str | None = None,
        timezone: str | None = None,
        include_heatmap: bool = True,
        include_binges: bool = True,
        include_devices: bool = True,
        user: str | None = None,
    ) -> dict[str, Any]:
        """Get listening clock persona, 7x24 heatmap, top binge sessions, biggest day, and device breakdown."""

        async def _impl(auth_ctx: api_keys.AuthContext) -> tuple[str | None, Any]:
            target = await api_keys.resolve_target_user(db, auth_ctx, user)
            tz_name = timezone or target["timezone"]
            start_utc, end_utc = analytics.resolve_date_range(range, tz_name, start, end)
            matrix = await analytics.get_heatmap(db, target["user_id"], tz_name, start_utc, end_utc)
            out: dict[str, Any] = {
                "user": target["username"],
                "timezone": tz_name,
                "persona": wrapped._listening_persona(matrix),
                "biggest_day": await analytics.get_biggest_day(
                    db, target["user_id"], tz_name, start_utc, end_utc
                ),
            }
            if include_heatmap:
                out["heatmap"] = matrix
            if include_binges:
                out["binges"] = await analytics.get_binges(db, target["user_id"], start_utc, end_utc)
            if include_devices:
                out["devices"] = await analytics.get_devices(db, target["user_id"], start_utc, end_utc)
            return target["user_id"], out

        return await _run_audited("get_listening_habits", "stats:read", ctx, _impl)

    @mcp.tool()
    async def get_vibe_profile(
        ctx: Context,
        range: str = "30d",
        start: str | None = None,
        end: str | None = None,
        timezone: str | None = None,
        user: str | None = None,
    ) -> dict[str, Any]:
        """Get mood distribution, top subgenres, and monthly energy/valence trajectory."""

        async def _impl(auth_ctx: api_keys.AuthContext) -> tuple[str | None, Any]:
            target = await api_keys.resolve_target_user(db, auth_ctx, user)
            tz_name = timezone or target["timezone"]
            start_utc, end_utc = analytics.resolve_date_range(range, tz_name, start, end)
            vibes = await analytics.get_vibe_evolution(db, target["user_id"], tz_name, start_utc, end_utc)
            genres = await analytics.get_top_genres(db, target["user_id"], start_utc, end_utc)
            subgenres = await analytics.get_top_subgenres(db, target["user_id"], start_utc, end_utc)
            return target["user_id"], {
                "user": target["username"],
                "top_genres": genres,
                "top_subgenres": subgenres,
                **vibes,
            }

        return await _run_audited("get_vibe_profile", "stats:read", ctx, _impl)

    @mcp.tool()
    async def get_monthly_timeline(
        ctx: Context,
        range: str = "all",
        start: str | None = None,
        end: str | None = None,
        timezone: str | None = None,
        user: str | None = None,
    ) -> dict[str, Any]:
        """Get chronological monthly listening minutes, plays, and top artist per month."""

        async def _impl(auth_ctx: api_keys.AuthContext) -> tuple[str | None, Any]:
            target = await api_keys.resolve_target_user(db, auth_ctx, user)
            tz_name = timezone or target["timezone"]
            start_utc, end_utc = analytics.resolve_date_range(range, tz_name, start, end)
            timeline = await analytics.get_monthly_timeline(
                db, target["user_id"], tz_name, start_utc, end_utc
            )
            return target["user_id"], {"user": target["username"], "months": timeline}

        return await _run_audited("get_monthly_timeline", "stats:read", ctx, _impl)

    @mcp.tool()
    async def get_wrapped_summary(
        ctx: Context,
        period_key: str = "all",
        start: str | None = None,
        end: str | None = None,
        generate_if_missing: bool = False,
        user: str | None = None,
    ) -> dict[str, Any]:
        """Fetch a stored Wrapped snapshot (or optionally generate one if missing)."""

        async def _impl(auth_ctx: api_keys.AuthContext) -> tuple[str | None, Any]:
            target = await api_keys.resolve_target_user(db, auth_ctx, user)
            async with db.connect() as conn:
                row = await (
                    await conn.execute(
                        "SELECT payload_json, generated_at FROM wrapped_snapshots WHERE user_id = ? AND period_key = ?",
                        (target["user_id"], period_key),
                    )
                ).fetchone()
            if row:
                data = json.loads(row["payload_json"])
                data["generated_at"] = row["generated_at"]
                return target["user_id"], data
            if not generate_if_missing:
                raise HTTPException(
                    status_code=404,
                    detail=f"No Wrapped snapshot found for '{period_key}'. Pass generate_if_missing=true to compute one.",
                )
            data = await wrapped.generate_wrapped_snapshot(
                db, target, period_key, start, end, settings=settings, jf_client=get_jf_client()
            )
            return target["user_id"], data

        return await _run_audited("get_wrapped_summary", "stats:read", ctx, _impl)

    @mcp.tool()
    async def search_tracks(
        ctx: Context,
        query: str | None = None,
        moods: list[str] | None = None,
        match_mode: str = "any",
        subgenres: list[str] | None = None,
        genres: list[str] | None = None,
        energy_min: int | None = None,
        energy_max: int | None = None,
        valence_min: int | None = None,
        valence_max: int | None = None,
        year_min: int | None = None,
        year_max: int | None = None,
        artist_ids: list[int] | None = None,
        artist_names: list[str] | None = None,
        exclude_artists: list[str] | None = None,
        min_plays: int | None = None,
        max_plays: int | None = None,
        max_skip_rate: float | None = None,
        min_completion_ratio: float | None = None,
        time_of_day: str | None = None,
        not_played_since_days: int | None = None,
        played_within_days: int | None = None,
        include_orphaned: bool = True,
        min_play_sec: int | None = None,
        range: str = "all",
        start: str | None = None,
        end: str | None = None,
        timezone: str | None = None,
        sort_by: str = "plays",
        sort_dir: str = "desc",
        limit: int = 25,
        offset: int = 0,
        detail_level: str = "compact",
        include_vibes: bool = True,
        include_behavior: bool = True,
        resolve_missing_ids: bool = False,
        user: str | None = None,
    ) -> dict[str, Any]:
        """Flexible composable track search combining artist vibes, metadata, and behavioral signals.

        Returns Jellyfin IDs (jellyfin_item_id, jellyfin_album_id, jellyfin_artist_id) for playlist curation.
        """

        async def _impl(auth_ctx: api_keys.AuthContext) -> tuple[str | None, Any]:
            target = await api_keys.resolve_target_user(db, auth_ctx, user)
            res = await discovery.search_tracks(
                db,
                target["user_id"],
                timezone or target["timezone"],
                jf_client=get_jf_client() if resolve_missing_ids else None,
                query=query,
                moods=moods,
                match_mode=match_mode if match_mode in ("any", "all") else "any",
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
                detail_level=detail_level if detail_level in ("compact", "full") else "compact",
                include_vibes=include_vibes,
                include_behavior=include_behavior,
                resolve_missing=resolve_missing_ids,
            )
            return target["user_id"], {"user": target["username"], **res}

        return await _run_audited("search_tracks", "stats:read", ctx, _impl)

    @mcp.tool()
    async def get_forgotten_favorites(
        ctx: Context,
        not_played_since_days: int = 60,
        min_plays: int = 3,
        max_skip_rate: float = 0.4,
        moods: list[str] | None = None,
        energy_min: int | None = None,
        energy_max: int | None = None,
        sort_by: str = "plays",
        limit: int = 25,
        offset: int = 0,
        detail_level: str = "compact",
        user: str | None = None,
    ) -> dict[str, Any]:
        """Find previously loved tracks (high plays, low skip rate) not played in N days."""

        async def _impl(auth_ctx: api_keys.AuthContext) -> tuple[str | None, Any]:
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
                detail_level=detail_level if detail_level in ("compact", "full") else "compact",
            )
            return target["user_id"], {"user": target["username"], **res}

        return await _run_audited("get_forgotten_favorites", "stats:read", ctx, _impl)

    @mcp.tool()
    async def get_recent_plays(
        ctx: Context,
        limit: int = 25,
        offset: int = 0,
        include_skipped: bool = True,
        range: str = "all",
        start: str | None = None,
        end: str | None = None,
        timezone: str | None = None,
        user: str | None = None,
    ) -> dict[str, Any]:
        """Get recent play events (including completion ratios, skipped flag, client/device, and Jellyfin IDs)."""

        async def _impl(auth_ctx: api_keys.AuthContext) -> tuple[str | None, Any]:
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
            return target["user_id"], {"user": target["username"], **res}

        return await _run_audited("get_recent_plays", "stats:read", ctx, _impl)

    @mcp.tool()
    async def get_track_lyrics(
        ctx: Context,
        track_ids: list[int],
        max_lines_per_track: int = 20,
    ) -> dict[str, Any]:
        """Fetch lyrics lines from Jellyfin for up to 10 tracks per call (for thematic playlist curation)."""

        async def _impl(auth_ctx: api_keys.AuthContext) -> tuple[str | None, Any]:
            res = await discovery.fetch_lyrics_batch(
                db, get_jf_client(), track_ids=track_ids, max_lines_per_track=max_lines_per_track
            )
            return auth_ctx.user["user_id"], res

        return await _run_audited("get_track_lyrics", "stats:read", ctx, _impl)

    @mcp.tool()
    async def resolve_jellyfin_ids(
        ctx: Context,
        artist_ids: list[int] | None = None,
        track_ids: list[int] | None = None,
        album_names: list[str] | None = None,
        max_lookups: int = 25,
    ) -> dict[str, Any]:
        """Perform read-only Jellyfin lookups to resolve & cache missing artist, album, or orphan track IDs."""

        async def _impl(auth_ctx: api_keys.AuthContext) -> tuple[str | None, Any]:
            res = await resolve_missing_ids(
                db,
                get_jf_client(),
                artist_ids=artist_ids,
                track_ids=track_ids,
                album_names=album_names,
                max_lookups=max_lookups,
            )
            return auth_ctx.user["user_id"], res

        return await _run_audited("resolve_jellyfin_ids", "stats:read", ctx, _impl)

    @mcp.tool()
    async def get_blend_summary(
        ctx: Context,
        partner: str,
        user: str | None = None,
    ) -> dict[str, Any]:
        """Compare listening taste with another opted-in user (requires blend:read scope + mutual allow_shared_blend)."""

        async def _impl(auth_ctx: api_keys.AuthContext) -> tuple[str | None, Any]:
            target = await api_keys.resolve_target_user(db, auth_ctx, user)
            # Resolve partner username or user_id
            async with db.connect() as conn:
                p_row = await (
                    await conn.execute(
                        "SELECT jellyfin_user_id FROM users WHERE jellyfin_user_id = ? OR LOWER(username) = LOWER(?) LIMIT 1",
                        (partner.strip(), partner.strip()),
                    )
                ).fetchone()
            if not p_row:
                raise HTTPException(status_code=404, detail=f"Partner '{partner}' not found")
            res = await blend.compute_partner_blend(db, target, p_row["jellyfin_user_id"])
            return target["user_id"], res

        return await _run_audited("get_blend_summary", "blend:read", ctx, _impl)

    @mcp.tool()
    async def get_sync_status(ctx: Context) -> dict[str, Any]:
        """Admin-only: check Playback Reporting sync state, user/play counts, and untagged artists."""

        async def _impl(auth_ctx: api_keys.AuthContext) -> tuple[str | None, Any]:
            async with db.connect() as conn:
                sync_rows = {
                    r["key"]: r["value"]
                    for r in await (await conn.execute("SELECT key, value FROM sync_state")).fetchall()
                }
                user_count = (await (await conn.execute("SELECT COUNT(*) FROM users")).fetchone())[0]
                play_count = (await (await conn.execute("SELECT COUNT(*) FROM play_events")).fetchone())[0]
                untagged = (
                    await (
                        await conn.execute(
                            "SELECT COUNT(*) FROM artists a LEFT JOIN artist_vibes av ON av.artist_id = a.id WHERE av.artist_id IS NULL"
                        )
                    ).fetchone()
                )[0]
            return auth_ctx.user["user_id"], {
                "sync_state": sync_rows,
                "user_count": user_count,
                "play_count": play_count,
                "untagged_artists": untagged,
                "openrouter_configured": bool(settings.openrouter_api_key),
            }

        return await _run_audited("get_sync_status", "admin", ctx, _impl)

    @mcp.tool()
    async def trigger_sync(ctx: Context, full_backfill: bool = False) -> dict[str, Any]:
        """Admin-only: trigger an incremental Playback Reporting sync (or full backfill)."""

        async def _impl(auth_ctx: api_keys.AuthContext) -> tuple[str | None, Any]:
            res = await get_sync_worker().run_sync(full_backfill=full_backfill)
            return auth_ctx.user["user_id"], res

        return await _run_audited("trigger_sync", "admin", ctx, _impl)

    @mcp.tool()
    async def trigger_vibe_tagging(
        ctx: Context,
        mode: str = "untagged",
        artist_ids: list[int] | None = None,
        force_refresh_sources: bool = False,
        limit: int | None = None,
    ) -> dict[str, Any]:
        """Admin-only: trigger grounded OpenRouter vibe/genre tagging (untagged, upgrade_legacy, or artist_ids)."""

        async def _impl(auth_ctx: api_keys.AuthContext) -> tuple[str | None, Any]:
            safe_mode = mode if mode in ("untagged", "upgrade_legacy", "artist_ids") else "untagged"
            res = await tag_untagged_artists(
                db,
                settings,
                batch_size=limit,
                mode=safe_mode,
                artist_ids=artist_ids,
                force_refresh_sources=force_refresh_sources,
            )
            return auth_ctx.user["user_id"], res

        return await _run_audited("trigger_vibe_tagging", "admin", ctx, _impl)

    raw_app = mcp.streamable_http_app(
        streamable_http_path="/",
        json_response=True,
        stateless_http=True,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )
    return mcp, MCPBearerAuthMiddleware(raw_app, db)
