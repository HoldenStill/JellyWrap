"""Background sync worker: Playback Reporting backfill, metadata snapshotting, and orphan recovery."""

import asyncio
import json
import re
import sqlite3
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from app.config import Settings
from app.db import Database
from app.services.jellyfin_client import JellyfinClient
from app.services.playback_reporting_query import build_playback_reporting_query

BATCH_SIZE = 1000


def normalize_text(value: str) -> str:
    """Normalize artist/track names for fuzzy matching and deduplication."""
    cleaned = re.sub(r"[^\w\s]", "", value.lower())
    return re.sub(r"\s+", " ", cleaned).strip()


def parse_jellyfin_timestamp(raw_ts: str, jellyfin_tz: str) -> str:
    """Convert naive server-local DateCreated timestamp into UTC ISO-8601."""
    ts = raw_ts.strip()
    if ts.endswith("Z"):
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    # Handle fractional seconds or space separator
    ts_clean = ts.replace(" ", "T")
    if "." in ts_clean:
        ts_clean = ts_clean.split(".", 1)[0]
    dt = datetime.fromisoformat(ts_clean)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=ZoneInfo(jellyfin_tz))
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_item_name(item_name: str) -> tuple[str, str]:
    """Parse 'Artist - Track' from Playback Reporting ItemName."""
    if " - " in item_name:
        artist, title = item_name.split(" - ", 1)
        return artist.strip() or "Unknown Artist", title.strip() or item_name.strip()
    return "Unknown Artist", item_name.strip() or "Unknown Track"


def compute_is_qualified(
    play_duration_sec: int, duration_sec: int | None, min_play_sec: int
) -> int:
    """Determine whether a play qualifies (>= min_play_sec or >= 50% of track)."""
    if play_duration_sec >= min_play_sec:
        return 1
    if duration_sec and duration_sec > 0 and play_duration_sec >= (duration_sec * 0.5):
        return 1
    return 0


def clamp_play_duration(raw_play_sec: int, duration_sec: int | None) -> int:
    """Clamp inflated Playback Reporting durations (e.g. paused mobile sessions)."""
    play_sec = max(0, raw_play_sec)
    if duration_sec and duration_sec > 0:
        return min(play_sec, duration_sec)
    return min(play_sec, 1800)


class SyncWorker:
    """Single-flight sync orchestrator for Jellyfin Playback Reporting."""

    def __init__(
        self, db: Database, jf_client: JellyfinClient, settings: Settings
    ) -> None:
        self.db = db
        self.jf_client = jf_client
        self.settings = settings
        self.sync_lock = asyncio.Lock()

    def _query_fallback_sqlite(self, last_rowid: int) -> list[dict[str, Any]]:
        db_path = Path(self.settings.playback_reporting_db_path)
        if not db_path.is_file():
            return []
        sql = build_playback_reporting_query(last_rowid, BATCH_SIZE)
        uri = f"file:{db_path.as_posix()}?mode=ro"
        conn = sqlite3.connect(uri, uri=True)
        conn.row_factory = sqlite3.Row
        try:
            rows = conn.execute(sql).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    async def _fetch_batch(self, last_rowid: int) -> list[dict[str, Any]]:
        sql = build_playback_reporting_query(last_rowid, BATCH_SIZE)
        try:
            return await self.jf_client.query_playback_reporting(sql)
        except Exception:
            if self.settings.playback_reporting_db_path:
                return await asyncio.to_thread(self._query_fallback_sqlite, last_rowid)
            raise

    async def _provision_users(self) -> dict[str, int]:
        """Auto-provision Jellyfin users and return {user_id: min_play_sec}."""
        try:
            jf_users = await self.jf_client.get_users()
        except Exception:
            jf_users = []

        async with self.db.write_lock:
            async with self.db.connect() as conn:
                for u in jf_users:
                    uid = u.get("Id")
                    if not uid:
                        continue
                    name = u.get("Name") or uid
                    is_admin = 1 if (u.get("Policy") or {}).get("IsAdministrator") else 0
                    await conn.execute(
                        """
                        INSERT INTO users (
                            jellyfin_user_id, username, display_name, is_admin, timezone
                        )
                        VALUES (?, ?, ?, ?, ?)
                        ON CONFLICT(jellyfin_user_id) DO UPDATE SET
                            username = excluded.username,
                            display_name = excluded.display_name,
                            is_admin = excluded.is_admin
                        """,
                        (uid, name, name, is_admin, self.settings.jellyfin_tz),
                    )
                await conn.commit()
                rows = await (
                    await conn.execute(
                        "SELECT jellyfin_user_id, min_play_sec FROM users"
                    )
                ).fetchall()
                return {r["jellyfin_user_id"]: r["min_play_sec"] for r in rows}

    async def _upsert_artist(
        self,
        conn: Any,
        name: str,
        mbid: str | None = None,
        art_key: str | None = None,
        jellyfin_artist_id: str | None = None,
    ) -> int:
        norm = normalize_text(name) or "unknown"
        cursor = await conn.execute(
            "SELECT id, musicbrainz_id, art_cache_key, jellyfin_artist_id FROM artists WHERE normalized_name = ?",
            (norm,),
        )
        row = await cursor.fetchone()
        if row:
            if (
                (mbid and not row["musicbrainz_id"])
                or (art_key and not row["art_cache_key"])
                or (jellyfin_artist_id and not row["jellyfin_artist_id"])
            ):
                await conn.execute(
                    """
                    UPDATE artists
                    SET musicbrainz_id = COALESCE(musicbrainz_id, ?),
                        art_cache_key = COALESCE(art_cache_key, ?),
                        jellyfin_artist_id = COALESCE(jellyfin_artist_id, ?)
                    WHERE id = ?
                    """,
                    (mbid, art_key, jellyfin_artist_id, row["id"]),
                )
            return int(row["id"])

        cur = await conn.execute(
            """
            INSERT INTO artists (name, normalized_name, musicbrainz_id, art_cache_key, jellyfin_artist_id)
            VALUES (?, ?, ?, ?, ?)
            """,
            (name, norm, mbid, art_key, jellyfin_artist_id),
        )
        return int(cur.lastrowid)

    async def _find_fuzzy_track(
        self, conn: Any, artist_name: str, title: str
    ) -> tuple[int, int | None] | None:
        norm_title = normalize_text(title)
        norm_artist = normalize_text(artist_name)
        if not norm_title:
            return None
        cursor = await conn.execute(
            """
            SELECT t.id, t.duration_sec, t.normalized_title, a.normalized_name AS artist_norm
            FROM tracks t
            LEFT JOIN track_artists ta ON ta.track_id = t.id AND ta.role = 'artist'
            LEFT JOIN artists a ON a.id = ta.artist_id
            WHERE t.is_orphaned = 0
              AND (t.normalized_title = ? OR t.normalized_title LIKE ?)
            LIMIT 25
            """,
            (norm_title, f"%{norm_title}%"),
        )
        candidates = await cursor.fetchall()
        best_score = 0.0
        best_match: tuple[int, int | None] | None = None
        for cand in candidates:
            t_score = SequenceMatcher(None, norm_title, cand["normalized_title"]).ratio()
            a_score = (
                SequenceMatcher(None, norm_artist, cand["artist_norm"] or "").ratio()
                if cand["artist_norm"]
                else 0.5
            )
            combined = 0.6 * t_score + 0.4 * a_score
            if combined > best_score and combined >= 0.82:
                best_score = combined
                best_match = (int(cand["id"]), cand["duration_sec"])
        return best_match

    async def run_sync(self, full_backfill: bool = False) -> dict[str, Any]:
        """Run incremental sync (or full backfill if requested)."""
        if self.sync_lock.locked():
            return {"status": "already_running"}

        async with self.sync_lock:
            user_thresholds = await self._provision_users()

            async with self.db.connect() as conn:
                row = await (
                    await conn.execute(
                        "SELECT value FROM sync_state WHERE key = 'last_synced_rowid'"
                    )
                ).fetchone()
                last_rowid = 0 if full_backfill else int(row["value"]) if row else 0

            total_inserted = 0
            batches = 0

            while True:
                rows = await self._fetch_batch(last_rowid)
                if not rows:
                    break
                batches += 1

                # Collect unseen Jellyfin ItemIds
                item_ids = list(
                    {str(r["ItemId"]) for r in rows if r.get("ItemId")}
                )
                async with self.db.connect() as conn:
                    placeholders = ",".join("?" for _ in item_ids)
                    existing_tracks: dict[str, tuple[int, int | None]] = {}
                    if item_ids:
                        cur = await conn.execute(
                            f"SELECT id, jellyfin_item_id, duration_sec FROM tracks WHERE jellyfin_item_id IN ({placeholders})",
                            item_ids,
                        )
                        for tr in await cur.fetchall():
                            existing_tracks[tr["jellyfin_item_id"]] = (
                                int(tr["id"]),
                                tr["duration_sec"],
                            )

                missing_ids = [iid for iid in item_ids if iid not in existing_tracks]
                fetched_items: dict[str, dict[str, Any]] = {}
                for i in range(0, len(missing_ids), 100):
                    chunk = missing_ids[i : i + 100]
                    try:
                        items = await self.jf_client.get_items_batch(chunk)
                        for item in items:
                            if item.get("Id"):
                                fetched_items[str(item["Id"])] = item
                    except Exception:
                        break

                # Resolve MusicArtist IDs, primary images & MBIDs before opening write lock
                artist_jf_meta: dict[str, tuple[str | None, str | None, str | None]] = {}
                artist_names_needed: set[str] = set()
                for item in fetched_items.values():
                    for a_name in item.get("Artists") or []:
                        artist_names_needed.add(a_name)
                    if item.get("AlbumArtist"):
                        artist_names_needed.add(item["AlbumArtist"])
                for a_name in artist_names_needed:
                    try:
                        dto = await self.jf_client.get_artist_by_name(a_name)
                        if dto and dto.get("Id"):
                            jf_aid = str(dto["Id"])
                            has_primary = bool((dto.get("ImageTags") or {}).get("Primary"))
                            art_k = f"item_{jf_aid}" if has_primary else None
                            mbid_k = (dto.get("ProviderIds") or {}).get("MusicBrainzArtist")
                            artist_jf_meta[a_name] = (jf_aid, mbid_k, art_k)
                        else:
                            artist_jf_meta[a_name] = (None, None, None)
                    except Exception:
                        artist_jf_meta[a_name] = (None, None, None)

                max_rowid_in_batch = last_rowid

                async with self.db.write_lock:
                    async with self.db.connect() as conn:
                        for r in rows:
                            row_id = int(r["row_id"])
                            if row_id > max_rowid_in_batch:
                                max_rowid_in_batch = row_id

                            user_id = str(r.get("UserId") or "").strip()
                            if not user_id:
                                continue
                            if user_id not in user_thresholds:
                                await conn.execute(
                                    """
                                    INSERT OR IGNORE INTO users (
                                        jellyfin_user_id, username, display_name, is_admin, timezone
                                    )
                                    VALUES (?, ?, ?, 0, ?)
                                    """,
                                    (user_id, user_id, user_id, self.settings.jellyfin_tz),
                                )
                                user_thresholds[user_id] = 30

                            jf_item_id = str(r.get("ItemId") or "").strip()
                            track_info = existing_tracks.get(jf_item_id)

                            if track_info is None:
                                item = fetched_items.get(jf_item_id)
                                if item:
                                    title = item.get("Name") or "Unknown Track"
                                    ticks = item.get("RunTimeTicks") or 0
                                    duration_sec = int(ticks // 10_000_000) if ticks else None
                                    album_name = item.get("Album") or ""
                                    release_year = item.get("ProductionYear")
                                    genres = item.get("Genres") or []
                                    mbid = (item.get("ProviderIds") or {}).get(
                                        "MusicBrainzTrack"
                                    )
                                    jf_album_id = str(item["AlbumId"]) if item.get("AlbumId") else None
                                    art_key = (
                                        f"item_{jf_album_id}"
                                        if jf_album_id
                                        else f"item_{jf_item_id}"
                                    )
                                    cur = await conn.execute(
                                        """
                                        INSERT OR IGNORE INTO tracks (
                                            jellyfin_item_id, jellyfin_album_id, title, normalized_title,
                                            album_name, duration_sec, release_year,
                                            genres_json, musicbrainz_id, art_cache_key, is_orphaned
                                        )
                                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
                                        """,
                                        (
                                            jf_item_id,
                                            jf_album_id,
                                            title,
                                            normalize_text(title),
                                            album_name,
                                            duration_sec,
                                            release_year,
                                            json.dumps(genres),
                                            mbid,
                                            art_key,
                                        ),
                                    )
                                    if cur.lastrowid:
                                        track_id = int(cur.lastrowid)
                                    else:
                                        row_t = await (
                                            await conn.execute(
                                                "SELECT id FROM tracks WHERE jellyfin_item_id = ?",
                                                (jf_item_id,),
                                            )
                                        ).fetchone()
                                        track_id = int(row_t["id"])

                                    artists_list = item.get("Artists") or []
                                    if not artists_list and item.get("AlbumArtist"):
                                        artists_list = [item["AlbumArtist"]]
                                    for a_name in artists_list:
                                        a_jf_id, a_mbid, a_art = artist_jf_meta.get(
                                            a_name, (None, None, None)
                                        )
                                        aid = await self._upsert_artist(
                                            conn,
                                            a_name,
                                            mbid=a_mbid,
                                            art_key=a_art,
                                            jellyfin_artist_id=a_jf_id,
                                        )
                                        await conn.execute(
                                            """
                                            INSERT OR IGNORE INTO track_artists (track_id, artist_id, role)
                                            VALUES (?, ?, 'artist')
                                            """,
                                            (track_id, aid),
                                        )
                                    for aa in (
                                        [item["AlbumArtist"]]
                                        if item.get("AlbumArtist")
                                        else []
                                    ):
                                        aa_jf_id, aa_mbid, aa_art = artist_jf_meta.get(
                                            aa, (None, None, None)
                                        )
                                        aid = await self._upsert_artist(
                                            conn,
                                            aa,
                                            mbid=aa_mbid,
                                            art_key=aa_art,
                                            jellyfin_artist_id=aa_jf_id,
                                        )
                                        await conn.execute(
                                            """
                                            INSERT OR IGNORE INTO track_artists (track_id, artist_id, role)
                                            VALUES (?, ?, 'album_artist')
                                            """,
                                            (track_id, aid),
                                        )
                                    track_info = (track_id, duration_sec)
                                else:
                                    # Orphaned item recovery
                                    artist_name, title = parse_item_name(
                                        str(r.get("ItemName") or "")
                                    )
                                    fuzzy = await self._find_fuzzy_track(
                                        conn, artist_name, title
                                    )
                                    if fuzzy:
                                        track_info = fuzzy
                                    else:
                                        cur = await conn.execute(
                                            """
                                            INSERT OR IGNORE INTO tracks (
                                                jellyfin_item_id, title, normalized_title,
                                                album_name, is_orphaned
                                            )
                                            VALUES (?, ?, ?, '', 1)
                                            """,
                                            (
                                                jf_item_id or None,
                                                title,
                                                normalize_text(title),
                                            ),
                                        )
                                        if cur.lastrowid:
                                            track_id = int(cur.lastrowid)
                                        else:
                                            row_t = await (
                                                await conn.execute(
                                                    "SELECT id FROM tracks WHERE jellyfin_item_id = ?",
                                                    (jf_item_id,),
                                                )
                                            ).fetchone()
                                            track_id = int(row_t["id"])
                                        aid = await self._upsert_artist(conn, artist_name)
                                        await conn.execute(
                                            """
                                            INSERT OR IGNORE INTO track_artists (track_id, artist_id, role)
                                            VALUES (?, ?, 'artist')
                                            """,
                                            (track_id, aid),
                                        )
                                        track_info = (track_id, None)

                                if jf_item_id:
                                    existing_tracks[jf_item_id] = track_info

                            track_id, duration_sec = track_info
                            raw_play_dur = int(r.get("PlayDuration") or 0)
                            play_dur = clamp_play_duration(raw_play_dur, duration_sec)
                            played_at_utc = parse_jellyfin_timestamp(
                                str(r["DateCreated"]), self.settings.jellyfin_tz
                            )
                            qualified = compute_is_qualified(
                                play_dur, duration_sec, user_thresholds[user_id]
                            )

                            cur = await conn.execute(
                                """
                                INSERT OR IGNORE INTO play_events (
                                    user_id, track_id, played_at_utc, play_duration_sec,
                                    client_name, device_name, source, source_row_id, is_qualified
                                )
                                VALUES (?, ?, ?, ?, ?, ?, 'jellyfin_pr', ?, ?)
                                """,
                                (
                                    user_id,
                                    track_id,
                                    played_at_utc,
                                    play_dur,
                                    str(r.get("ClientName") or ""),
                                    str(r.get("DeviceName") or ""),
                                    row_id,
                                    qualified,
                                ),
                            )
                            if cur.rowcount > 0:
                                total_inserted += 1

                        await conn.execute(
                            """
                            INSERT INTO sync_state (key, value, updated_at)
                            VALUES ('last_synced_rowid', ?, strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
                            ON CONFLICT(key) DO UPDATE SET
                                value = excluded.value,
                                updated_at = excluded.updated_at
                            """,
                            (str(max_rowid_in_batch),),
                        )
                        await conn.execute(
                            """
                            INSERT INTO sync_state (key, value, updated_at)
                            VALUES ('last_sync_at', strftime('%Y-%m-%dT%H:%M:%SZ', 'now'), strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
                            ON CONFLICT(key) DO UPDATE SET
                                value = excluded.value,
                                updated_at = excluded.updated_at
                            """
                        )
                        await conn.commit()

                last_rowid = max_rowid_in_batch
                if len(rows) < BATCH_SIZE:
                    break

            return {
                "status": "ok",
                "batches": batches,
                "inserted": total_inserted,
                "last_synced_rowid": last_rowid,
            }
