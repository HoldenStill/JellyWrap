"""Artwork proxy and disk cache under /data/art_cache."""

import re
from pathlib import Path

from app.services.jellyfin_client import JellyfinClient

SAFE_KEY_RE = re.compile(r"^[a-zA-Z0-9_-]+$")


def _detect_media_type(data: bytes) -> str:
    if data.startswith(b"\x89PNG"):
        return "image/png"
    if data.startswith(b"RIFF") and b"WEBP" in data[:16]:
        return "image/webp"
    return "image/jpeg"


async def get_or_fetch_artwork(
    cache_key: str,
    art_cache_dir: Path,
    jf_client: JellyfinClient,
) -> tuple[bytes, str] | None:
    """Return cached artwork bytes or fetch from Jellyfin and cache on disk."""
    if not SAFE_KEY_RE.match(cache_key):
        return None

    art_cache_dir.mkdir(parents=True, exist_ok=True)
    cached_file = art_cache_dir / f"{cache_key}.img"
    if cached_file.is_file():
        data = cached_file.read_bytes()
        return data, _detect_media_type(data)

    if cache_key.startswith("item_"):
        item_id = cache_key.removeprefix("item_")
        fetched = await jf_client.fetch_artwork(item_id)
        if fetched is None:
            return None
        data, content_type = fetched
        cached_file.write_bytes(data)
        return data, content_type

    return None
