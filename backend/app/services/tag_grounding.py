"""MusicBrainz and Last.fm external tag grounding client with SQLite caching."""

import asyncio
import json
import re
import time
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
from typing import Any

import httpx

from app.config import Settings
from app.db import Database

MB_BASE_URL = "https://musicbrainz.org/ws/2"
LFM_BASE_URL = "https://ws.audioscrobbler.com/2.0/"
MB_MIN_INTERVAL_SEC = 1.1
LFM_MIN_INTERVAL_SEC = 0.25
CACHE_TTL_DAYS = 180

_mb_lock = asyncio.Lock()
_mb_last_req = 0.0
_lfm_lock = asyncio.Lock()
_lfm_last_req = 0.0

NOISE_TAGS = frozenset(
    {
        "seen live",
        "favorite",
        "favorites",
        "favourite",
        "favourites",
        "my favorites",
        "my favourites",
        "albums i own",
        "spotify",
        "apple music",
        "check out",
        "awesome",
        "amazing",
        "best",
        "good",
        "great",
        "love",
        "loved",
        "cool",
        "nice",
        "epic",
        "beautiful",
        "music",
        "all",
        "misc",
        "other",
        "unknown",
        "todo",
        "to listen",
        "listen later",
        "wishlist",
        "owned",
        "vinyl",
        "cd",
        "mp3",
        "flac",
        "bandcamp",
        "soundcloud",
        "youtube",
        "tiktok",
        "genius",
        "genius level",
        "recommended",
        "underrated",
        "overrated",
        "classic",
        "masterpiece",
        "perfect",
        "legend",
        "legends",
        "goat",
        "god",
        "fixme",
    }
)

_NOISE_PATTERNS = (
    re.compile(r"^under \d+ listeners$"),
    re.compile(r"^less than \d+ listeners$"),
    re.compile(r"^\d{4}s?$"),  # Pure years/decades like "2000s" or "1997"
    re.compile(r"^my .+"),
    re.compile(r"^i saw .+"),
    re.compile(r"^seen .+ live$"),
    re.compile(r"^best of .+"),
)


def _norm(value: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", "", value.lower())).strip()


def filter_folksonomy_tags(
    raw_tags: list[dict[str, Any]],
    *,
    artist_name: str = "",
    min_count: int = 5,
    max_tags: int = 20,
) -> list[dict[str, Any]]:
    """Filter noise/junk/self-referential tags from Last.fm or MusicBrainz tags."""
    if not raw_tags:
        return []

    norm_artist = _norm(artist_name)
    cleaned: dict[str, dict[str, Any]] = {}
    max_seen = max((int(t.get("count") or 0) for t in raw_tags), default=0)
    # Apply min_count threshold only when the artist actually has popular tags
    effective_min = min_count if max_seen >= 20 else 1

    for t in raw_tags:
        raw_name = str(t.get("name") or "").strip()
        if not raw_name or len(raw_name) > 45:
            continue
        low = raw_name.lower()
        if low in NOISE_TAGS:
            continue
        if norm_artist and _norm(low) == norm_artist:
            continue
        if any(pat.match(low) for pat in _NOISE_PATTERNS):
            continue
        count = int(t.get("count") or 0)
        if count < effective_min:
            continue
        existing = cleaned.get(low)
        if existing is None or count > existing["count"]:
            cleaned[low] = {"name": raw_name, "count": count}

    ranked = sorted(cleaned.values(), key=lambda x: (-x["count"], x["name"].lower()))
    return ranked[:max_tags]


async def _rate_limit_mb(skip_sleep: bool) -> None:
    global _mb_last_req
    if skip_sleep:
        return
    async with _mb_lock:
        elapsed = time.monotonic() - _mb_last_req
        if elapsed < MB_MIN_INTERVAL_SEC:
            await asyncio.sleep(MB_MIN_INTERVAL_SEC - elapsed)
        _mb_last_req = time.monotonic()


async def _rate_limit_lfm(skip_sleep: bool) -> None:
    global _lfm_last_req
    if skip_sleep:
        return
    async with _lfm_lock:
        elapsed = time.monotonic() - _lfm_last_req
        if elapsed < LFM_MIN_INTERVAL_SEC:
            await asyncio.sleep(LFM_MIN_INTERVAL_SEC - elapsed)
        _lfm_last_req = time.monotonic()


async def fetch_musicbrainz_artist_tags(
    artist_name: str,
    musicbrainz_id: str | None,
    settings: Settings,
    http_client: httpx.AsyncClient | None = None,
) -> tuple[str | None, list[dict[str, Any]], list[dict[str, Any]]]:
    """Fetch (resolved_mbid, genres, tags) from MusicBrainz WS/2 with 1.1s rate limiting."""
    if not settings.musicbrainz_enabled:
        return musicbrainz_id, [], []

    headers = {"User-Agent": settings.musicbrainz_user_agent, "Accept": "application/json"}
    owns_client = http_client is None
    client = http_client or httpx.AsyncClient(timeout=15.0)
    resolved_mbid = musicbrainz_id.strip() if musicbrainz_id else None

    try:
        # 1. If MBID missing, search by exact artist name
        if not resolved_mbid:
            await _rate_limit_mb(skip_sleep=not owns_client)
            resp = await client.get(
                f"{MB_BASE_URL}/artist",
                headers=headers,
                params={"query": f'artist:"{artist_name}"', "limit": 3, "fmt": "json"},
            )
            if resp.status_code == 200:
                candidates = (resp.json() or {}).get("artists") or []
                norm_target = _norm(artist_name)
                best_id: str | None = None
                best_score = 0.0
                for cand in candidates:
                    cand_name = cand.get("name") or ""
                    mb_score = int(cand.get("score") or 0) / 100.0
                    sim = SequenceMatcher(None, norm_target, _norm(cand_name)).ratio()
                    combined = max(sim, mb_score) if sim >= 0.85 else sim
                    if sim >= 0.90 and combined > best_score and cand.get("id"):
                        best_score = combined
                        best_id = str(cand["id"])
                resolved_mbid = best_id

        if not resolved_mbid:
            return None, [], []

        # 2. Fetch curated genres + tags by MBID
        await _rate_limit_mb(skip_sleep=not owns_client)
        resp = await client.get(
            f"{MB_BASE_URL}/artist/{resolved_mbid}",
            headers=headers,
            params={"inc": "genres+tags", "fmt": "json"},
        )
        if resp.status_code != 200:
            return resolved_mbid, [], []
        data = resp.json() or {}
        raw_genres = [
            {"name": g.get("name", ""), "count": int(g.get("count") or 1)}
            for g in (data.get("genres") or [])
            if g.get("name")
        ]
        raw_genres.sort(key=lambda x: (-x["count"], x["name"].lower()))
        genres = raw_genres[:10]

        tags = filter_folksonomy_tags(
            [
                {"name": t.get("name", ""), "count": int(t.get("count") or 0)}
                for t in (data.get("tags") or [])
            ],
            artist_name=artist_name,
            min_count=1,
            max_tags=15,
        )
        return resolved_mbid, genres, tags
    except Exception:
        return resolved_mbid, [], []
    finally:
        if owns_client:
            await client.aclose()


async def fetch_lastfm_artist_tags(
    artist_name: str,
    musicbrainz_id: str | None,
    settings: Settings,
    http_client: httpx.AsyncClient | None = None,
) -> list[dict[str, Any]]:
    """Fetch weighted & noise-filtered tags from Last.fm artist.getTopTags."""
    if not settings.lastfm_api_key:
        return []

    headers = {"User-Agent": settings.musicbrainz_user_agent, "Accept": "application/json"}
    params: dict[str, Any] = {
        "method": "artist.getTopTags",
        "api_key": settings.lastfm_api_key,
        "format": "json",
        "autocorrect": 1,
    }
    if musicbrainz_id:
        params["mbid"] = musicbrainz_id
    else:
        params["artist"] = artist_name

    owns_client = http_client is None
    client = http_client or httpx.AsyncClient(timeout=15.0)
    try:
        await _rate_limit_lfm(skip_sleep=not owns_client)
        resp = await client.get(LFM_BASE_URL, headers=headers, params=params)
        if resp.status_code != 200:
            return []
        data = resp.json() or {}
        if "error" in data and musicbrainz_id:
            # Retry by artist name if MBID missed in Last.fm
            await _rate_limit_lfm(skip_sleep=not owns_client)
            params.pop("mbid", None)
            params["artist"] = artist_name
            resp = await client.get(LFM_BASE_URL, headers=headers, params=params)
            if resp.status_code != 200:
                return []
            data = resp.json() or {}

        raw_tags = ((data.get("toptags") or {}).get("tag")) or []
        if isinstance(raw_tags, dict):
            raw_tags = [raw_tags]
        return filter_folksonomy_tags(
            [
                {"name": t.get("name", ""), "count": int(t.get("count") or 0)}
                for t in raw_tags
            ],
            artist_name=artist_name,
            min_count=5,
            max_tags=20,
        )
    except Exception:
        return []
    finally:
        if owns_client:
            await client.aclose()


def _is_stale(fetched_at: str | None) -> bool:
    if not fetched_at:
        return True
    try:
        dt = datetime.fromisoformat(fetched_at.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return datetime.now(timezone.utc) - dt > timedelta(days=CACHE_TTL_DAYS)
    except ValueError:
        return True


async def fetch_and_cache_artist_tags(
    db: Database,
    artists: list[dict[str, Any]],
    settings: Settings,
    *,
    force_refresh: bool = False,
    http_client: httpx.AsyncClient | None = None,
) -> dict[int, dict[str, Any]]:
    """Load cached MusicBrainz/Last.fm tags from SQLite, fetching only missing/stale rows."""
    if not artists:
        return {}

    artist_ids = [int(a["artist_id"]) for a in artists]
    placeholders = ",".join("?" for _ in artist_ids)
    cached: dict[int, dict[str, Any]] = {}

    async with db.connect() as conn:
        rows = await (
            await conn.execute(
                f"""
                SELECT artist_id, musicbrainz_genres_json, musicbrainz_tags_json,
                       lastfm_tags_json, fetched_at
                FROM artist_tag_sources
                WHERE artist_id IN ({placeholders})
                """,
                artist_ids,
            )
        ).fetchall()
        for r in rows:
            cached[int(r["artist_id"])] = {
                "musicbrainz_genres": json.loads(r["musicbrainz_genres_json"] or "[]"),
                "musicbrainz_tags": json.loads(r["musicbrainz_tags_json"] or "[]"),
                "lastfm_tags": json.loads(r["lastfm_tags_json"] or "[]"),
                "fetched_at": r["fetched_at"],
            }

    to_fetch: list[dict[str, Any]] = []
    for a in artists:
        aid = int(a["artist_id"])
        existing = cached.get(aid)
        if not force_refresh and existing and not _is_stale(existing["fetched_at"]):
            continue
        to_fetch.append(a)

    if not to_fetch or (not settings.musicbrainz_enabled and not settings.lastfm_api_key):
        return cached

    updates: list[tuple[int, str | None, list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]] = []
    for a in to_fetch:
        aid = int(a["artist_id"])
        name = a["name"]
        mbid = a.get("musicbrainz_id")
        resolved_mbid, mb_genres, mb_tags = await fetch_musicbrainz_artist_tags(
            name, mbid, settings, http_client=http_client
        )
        lfm_tags = await fetch_lastfm_artist_tags(
            name, resolved_mbid, settings, http_client=http_client
        )
        updates.append((aid, resolved_mbid, mb_genres, mb_tags, lfm_tags))
        cached[aid] = {
            "musicbrainz_genres": mb_genres,
            "musicbrainz_tags": mb_tags,
            "lastfm_tags": lfm_tags,
            "fetched_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }

    async with db.write_lock:
        async with db.connect() as conn:
            for aid, resolved_mbid, mb_genres, mb_tags, lfm_tags in updates:
                if resolved_mbid:
                    await conn.execute(
                        """
                        UPDATE artists
                        SET musicbrainz_id = COALESCE(musicbrainz_id, ?)
                        WHERE id = ?
                        """,
                        (resolved_mbid, aid),
                    )
                await conn.execute(
                    """
                    INSERT INTO artist_tag_sources (
                        artist_id, musicbrainz_genres_json, musicbrainz_tags_json,
                        lastfm_tags_json, fetched_at
                    )
                    VALUES (?, ?, ?, ?, strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
                    ON CONFLICT(artist_id) DO UPDATE SET
                        musicbrainz_genres_json = excluded.musicbrainz_genres_json,
                        musicbrainz_tags_json = excluded.musicbrainz_tags_json,
                        lastfm_tags_json = excluded.lastfm_tags_json,
                        fetched_at = excluded.fetched_at
                    """,
                    (
                        aid,
                        json.dumps(mb_genres),
                        json.dumps(mb_tags),
                        json.dumps(lfm_tags),
                    ),
                )
            await conn.commit()

    return cached
