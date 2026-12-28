"""FastAPI application entrypoint, lifespan management, and health endpoint."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from app.config import Settings, get_settings
from app.db import Database, create_database
from app.routers import admin, analytics, api_keys, artwork, audio, auth, blend, imports, users, wrapped
from app.services.jellyfin_client import JellyfinClient
from app.services.openrouter import seed_default_copy_cache, tag_untagged_artists
from app.services.sync_worker import SyncWorker


async def _background_sync_loop(app: FastAPI, interval_minutes: int) -> None:
    """Periodic background sync loop (initial backfill on startup + 15m poll)."""
    while True:
        with suppress(Exception):
            await app.state.sync_worker.run_sync(full_backfill=False)
            await tag_untagged_artists(app.state.db, app.state.settings)
        await asyncio.sleep(max(1, interval_minutes) * 60)


def create_app(settings: Settings | None = None, enable_scheduler: bool = True) -> FastAPI:
    """Create and configure the FastAPI application."""
    resolved_settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        db = create_database(resolved_settings)
        migration_version = await db.init()
        await seed_default_copy_cache(db)
        jf_client = JellyfinClient(
            resolved_settings.jellyfin_url,
            resolved_settings.jellyfin_admin_api_key,
        )
        sync_worker = SyncWorker(db, jf_client, resolved_settings)

        app.state.settings = resolved_settings
        app.state.db = db
        app.state.migration_version = migration_version
        app.state.jellyfin_client = jf_client
        app.state.sync_worker = sync_worker

        bg_task: asyncio.Task[None] | None = None
        if enable_scheduler and resolved_settings.jellyfin_admin_api_key:
            bg_task = asyncio.create_task(
                _background_sync_loop(app, resolved_settings.sync_interval_minutes)
            )
        try:
            yield
        finally:
            if bg_task is not None:
                bg_task.cancel()
                with suppress(asyncio.CancelledError):
                    await bg_task

    app = FastAPI(title="JellyWrap", version="0.1.0", lifespan=lifespan)

    @app.middleware("http")
    async def subpath_prefix_middleware(request: Request, call_next):
        path = request.scope.get("path", "")
        if path == "/wrapped":
            qs = request.url.query
            target = f"/wrapped/?{qs}" if qs else "/wrapped/"
            return RedirectResponse(url=target, status_code=301)
        if path.startswith("/wrapped/"):
            stripped = path[len("/wrapped") :]
            request.scope["path"] = stripped
            if "raw_path" in request.scope and isinstance(request.scope["raw_path"], bytes):
                raw = request.scope["raw_path"]
                if raw.startswith(b"/wrapped/"):
                    request.scope["raw_path"] = raw[len(b"/wrapped") :]
        return await call_next(request)

    app.include_router(auth.router)
    app.include_router(users.router)
    app.include_router(api_keys.router)
    app.include_router(admin.router)
    app.include_router(artwork.router)
    app.include_router(audio.router)
    app.include_router(imports.router)
    app.include_router(analytics.router)
    app.include_router(blend.router)
    app.include_router(wrapped.router)

    @app.get("/api/health")
    async def health(request: Request) -> dict:
        db: Database = request.app.state.db
        async with db.connect() as conn:
            cursor = await conn.execute(
                "SELECT key, value, updated_at FROM sync_state"
            )
            sync_rows = {row["key"]: row["value"] for row in await cursor.fetchall()}
        return {
            "status": "ok",
            "migration_version": request.app.state.migration_version,
            "sync_state": sync_rows,
        }

    # Serve static SPA assets if built
    static_dir = Path(__file__).resolve().parent.parent.parent / "frontend" / "dist"
    if static_dir.is_dir():
        assets_dir = static_dir / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

        @app.get("/{full_path:path}")
        async def serve_spa(full_path: str) -> FileResponse:
            candidate = static_dir / full_path
            if full_path and candidate.is_file():
                return FileResponse(candidate)
            return FileResponse(static_dir / "index.html")

    return app


app = create_app()
