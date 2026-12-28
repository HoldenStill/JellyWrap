"""Async Jellyfin API client wrapper."""

from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

import httpx


@dataclass(slots=True)
class JellyfinAuthResult:
    """Verified Jellyfin user identity extracted from AuthenticateByName."""

    user_id: str
    username: str
    display_name: str
    is_admin: bool


class JellyfinAuthError(Exception):
    """Raised when Jellyfin rejects user credentials."""


class JellyfinClient:
    """Server-side async HTTP client for Jellyfin."""

    def __init__(self, base_url: str, admin_api_key: str) -> None:
        self.base_url = base_url.rstrip("/")
        self.admin_api_key = admin_api_key
        self._auth_header_prefix = (
            'MediaBrowser Client="JellyWrap", Device="Server", '
            'DeviceId="jellywrap-server", Version="0.1.0"'
        )

    def _admin_headers(self) -> dict[str, str]:
        return {
            "Authorization": f'{self._auth_header_prefix}, Token="{self.admin_api_key}"',
            "X-Emby-Token": self.admin_api_key,
            "X-Emby-Authorization": self._auth_header_prefix,
        }

    async def authenticate_user(
        self, username: str, password: str
    ) -> JellyfinAuthResult:
        """Verify credentials via POST /Users/AuthenticateByName and discard password."""
        async with httpx.AsyncClient(
            base_url=self.base_url, timeout=15.0, follow_redirects=True
        ) as client:
            resp = await client.post(
                "/Users/AuthenticateByName",
                headers={
                    "Authorization": self._auth_header_prefix,
                    "X-Emby-Authorization": self._auth_header_prefix,
                    "Content-Type": "application/json",
                },
                json={"Username": username, "Pw": password},
            )
            if resp.status_code in (400, 401, 403):
                print(
                    f"[JellyfinAuth] {resp.status_code} from {self.base_url}/Users/AuthenticateByName: {resp.text[:300]}",
                    flush=True,
                )
                raise JellyfinAuthError("Invalid Jellyfin username or password")
            resp.raise_for_status()
            payload = resp.json()

        user = payload.get("User") or {}
        policy = user.get("Policy") or {}
        user_id = user.get("Id")
        if not user_id:
            raise JellyfinAuthError("Jellyfin response missing User.Id")

        name = user.get("Name") or username
        return JellyfinAuthResult(
            user_id=user_id,
            username=name,
            display_name=name,
            is_admin=bool(policy.get("IsAdministrator", False)),
        )

    async def get_users(self) -> list[dict[str, Any]]:
        """Fetch all Jellyfin users for auto-provisioning during sync."""
        async with httpx.AsyncClient(
            base_url=self.base_url, timeout=15.0
        ) as client:
            resp = await client.get("/Users", headers=self._admin_headers())
            resp.raise_for_status()
            return list(resp.json())

    async def query_playback_reporting(
        self, sql: str
    ) -> list[dict[str, Any]]:
        """Execute a custom query against Playback Reporting plugin."""
        async with httpx.AsyncClient(
            base_url=self.base_url, timeout=30.0
        ) as client:
            resp = await client.post(
                "/user_usage_stats/submit_custom_query",
                headers=self._admin_headers(),
                json={"CustomQueryString": sql},
            )
            resp.raise_for_status()
            data = resp.json()

        # Playback Reporting returns either {"colums": [...], "results": [[...], ...]}
        # or a list of dicts depending on version. Normalize to list[dict].
        if isinstance(data, list):
            return data
        columns = data.get("colums") or data.get("columns") or []
        results = data.get("results") or []
        rows: list[dict[str, Any]] = []
        for row in results:
            if isinstance(row, dict):
                rows.append(row)
            elif isinstance(row, list) and columns:
                rows.append(dict(zip(columns, row)))
        return rows

    async def get_items_batch(self, item_ids: list[str]) -> list[dict[str, Any]]:
        """Batch-fetch Jellyfin item metadata for snapshotting."""
        if not item_ids:
            return []
        async with httpx.AsyncClient(
            base_url=self.base_url, timeout=30.0
        ) as client:
            resp = await client.get(
                "/Items",
                headers=self._admin_headers(),
                params={
                    "Ids": ",".join(item_ids),
                    "Fields": "Genres,ProviderIds,RunTimeTicks,ProductionYear,AlbumArtist,Artists",
                },
            )
            resp.raise_for_status()
            data = resp.json()
            return list(data.get("Items") or [])

    async def fetch_artwork(
        self, item_id: str, image_type: str = "Primary"
    ) -> tuple[bytes, str] | None:
        """Fetch item artwork bytes and content-type using admin key."""
        async with httpx.AsyncClient(
            base_url=self.base_url, timeout=15.0
        ) as client:
            resp = await client.get(
                f"/Items/{item_id}/Images/{image_type}",
                headers=self._admin_headers(),
                params={"maxWidth": 600, "quality": 90},
            )
            if resp.status_code == 404:
                return None
            resp.raise_for_status()
            content_type = resp.headers.get("content-type", "image/jpeg")
            return resp.content, content_type

    async def open_audio_stream(
        self, item_id: str, range_header: str | None = None
    ) -> tuple[httpx.AsyncClient, httpx.Response]:
        """Open a streaming audio response from Jellyfin with optional Range header."""
        headers = self._admin_headers()
        if range_header:
            headers["Range"] = range_header
        client = httpx.AsyncClient(
            base_url=self.base_url, timeout=30.0, follow_redirects=True
        )
        req = client.build_request(
            "GET",
            f"/Audio/{item_id}/stream",
            params={"static": "true"},
            headers=headers,
        )
        resp = await client.send(req, stream=True)
        return client, resp

    async def get_artist_by_name(self, name: str) -> dict[str, Any] | None:
        """Fetch MusicArtist metadata by name from Jellyfin."""
        if not name:
            return None
        try:
            async with httpx.AsyncClient(
                base_url=self.base_url, timeout=10.0
            ) as client:
                resp = await client.get(
                    f"/Artists/{quote(name)}",
                    headers=self._admin_headers(),
                    params={"Fields": "ProviderIds"},
                )
                if resp.status_code == 404:
                    return None
                resp.raise_for_status()
                return dict(resp.json())
        except Exception:
            return None

    async def fetch_track_lyrics(self, item_id: str) -> list[str] | None:
        """Fetch lyrics lines from Jellyfin /Audio/{item_id}/Lyrics, returning None on 404/error."""
        if not item_id:
            return None
        try:
            async with httpx.AsyncClient(
                base_url=self.base_url, timeout=10.0
            ) as client:
                resp = await client.get(
                    f"/Audio/{item_id}/Lyrics",
                    headers=self._admin_headers(),
                )
                if resp.status_code == 404:
                    return None
                resp.raise_for_status()
                data = resp.json()
        except Exception:
            return None

        raw_lyrics = data.get("Lyrics") or []
        lines: list[str] = []
        for entry in raw_lyrics:
            text = (entry.get("Text") or "").strip() if isinstance(entry, dict) else ""
            if text:
                lines.append(text)
        return lines or None

    async def search_audio_items(
        self, query: str, limit: int = 10
    ) -> list[dict[str, Any]]:
        """Search Jellyfin Audio items by text (read-only)."""
        clean_q = query.strip()
        if not clean_q:
            return []
        try:
            async with httpx.AsyncClient(
                base_url=self.base_url, timeout=15.0
            ) as client:
                resp = await client.get(
                    "/Items",
                    headers=self._admin_headers(),
                    params={
                        "IncludeItemTypes": "Audio",
                        "Recursive": "true",
                        "SearchTerm": clean_q,
                        "Limit": max(1, min(50, limit)),
                        "Fields": "ProviderIds,RunTimeTicks,ProductionYear,AlbumArtist,Artists,Genres",
                    },
                )
                resp.raise_for_status()
                return list((resp.json() or {}).get("Items") or [])
        except Exception:
            return []

    async def get_album_by_name(
        self, album_name: str, artist_name: str | None = None
    ) -> dict[str, Any] | None:
        """Look up a MusicAlbum in Jellyfin by name (and optional artist hint)."""
        clean_album = album_name.strip()
        if not clean_album:
            return None
        try:
            async with httpx.AsyncClient(
                base_url=self.base_url, timeout=15.0
            ) as client:
                resp = await client.get(
                    "/Items",
                    headers=self._admin_headers(),
                    params={
                        "IncludeItemTypes": "MusicAlbum",
                        "Recursive": "true",
                        "SearchTerm": clean_album,
                        "Limit": 10,
                        "Fields": "ProviderIds,AlbumArtist,Artists",
                    },
                )
                resp.raise_for_status()
                items = list((resp.json() or {}).get("Items") or [])
        except Exception:
            return None

        target_album = clean_album.lower()
        target_artist = artist_name.strip().lower() if artist_name else None
        for item in items:
            if (item.get("Name") or "").strip().lower() != target_album:
                continue
            if not target_artist:
                return item
            item_artists = [
                a.strip().lower()
                for a in ([item.get("AlbumArtist")] + list(item.get("Artists") or []))
                if a
            ]
            if target_artist in item_artists:
                return item
        return items[0] if (items and not target_artist) else None
