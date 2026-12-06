"""Shared pytest fixtures for JellyWrap backend tests."""

from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
import pytest_asyncio

from app.config import Settings
from app.main import create_app


@pytest.fixture
def test_settings(tmp_path: Path) -> Settings:
    """Create isolated temporary Settings for each test."""
    return Settings(
        jellyfin_url="http://jellyfin.test:8096",
        jellyfin_admin_api_key="test-admin-key",
        jellyfin_tz="America/Chicago",
        session_secret="test-session-secret-12345",
        session_secure=False,
        data_dir=tmp_path / "data",
        openrouter_api_key="",
    )


@pytest_asyncio.fixture
async def client(test_settings: Settings) -> AsyncIterator[httpx.AsyncClient]:
    """Provide an AsyncClient wired to a fresh FastAPI app with lifespan."""
    app = create_app(test_settings)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as async_client:
            yield async_client
