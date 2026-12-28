"""Application configuration loaded from environment variables."""

from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime settings for JellyWrap."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    jellyfin_url: str = "http://localhost:8096"
    jellyfin_admin_api_key: str = ""
    jellyfin_tz: str = "UTC"

    playback_reporting_db_path: str = ""

    session_secret: str = "dev-insecure-change-me"
    session_secure: bool = False
    session_max_age_sec: int = 60 * 60 * 24 * 30  # 30 days

    data_dir: Path = Path("/data")
    sync_interval_minutes: int = 15

    openrouter_api_key: str = ""
    openrouter_model: str = "google/gemini-2.5-flash"

    mcp_enabled: bool = True
    audit_log_max_per_key: int = 500
    audit_log_retention_days: int = 30

    lastfm_api_key: str = ""
    musicbrainz_enabled: bool = True
    musicbrainz_user_agent: str = (
        "JellyWrap/0.1 (https://github.com/HoldenStill/JellyWrap)"
    )
    openrouter_web_fallback: bool = True
    openrouter_web_max_per_run: int = 10
    vibe_batch_size: int = 8

    @field_validator("jellyfin_url")
    @classmethod
    def _strip_trailing_slash(cls, v: str) -> str:
        return v.rstrip("/")

    @field_validator("jellyfin_tz")
    @classmethod
    def _validate_tz(cls, v: str) -> str:
        try:
            ZoneInfo(v)
        except ZoneInfoNotFoundError as exc:
            raise ValueError(f"Invalid timezone: {v}") from exc
        return v

    @property
    def db_path(self) -> Path:
        return self.data_dir / "app.db"

    @property
    def art_cache_dir(self) -> Path:
        return self.data_dir / "art_cache"


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()
