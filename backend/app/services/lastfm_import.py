"""Last.fm CSV import, deduplication, and orphan reconciliation scoped to session user."""

import csv
import io
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from app.db import Database
from app.services.sync_worker import normalize_text


@dataclass(slots=True)
class LastfmRow:
    artist: str
    album: str
    track: str
    played_at: datetime


def _parse_uts_or_date(raw: str) -> datetime | None:
    val = raw.strip()
    if not val:
        return None
    if val.isdigit():
        return datetime.fromtimestamp(int(val), tz=timezone.utc)
    for fmt in ("%d %b %Y %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%SZ"):
        try:
            dt = datetime.strptime(val, fmt)
            return dt.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    try:
        dt = datetime.fromisoformat(val.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except ValueError:
        return None


def parse_lastfm_csv(csv_text: str) -> list[LastfmRow]:
    """Parse standard Last.fm CSV exports (uts, artist, album, track)."""
    reader = csv.DictReader(io.StringIO(csv_text))
    if not reader.fieldnames:
        return []
    lower_map = {f.lower().strip(): f for f in reader.fieldnames}
    artist_col = lower_map.get("artist") or lower_map.get("artist_name")
    album_col = lower_map.get("album") or lower_map.get("album_name")
    track_col = lower_map.get("track") or lower_map.get("track_name")
    ts_col = (
        lower_map.get("uts")
        or lower_map.get("timestamp")
        or lower_map.get("date")
        or lower_map.get("played_at")
    )
    if not (artist_col and track_col and ts_col):
        return []

    rows: list[LastfmRow] = []
    for raw in reader:
        artist = (raw.get(artist_col) or "").strip()
        track = (raw.get(track_col) or "").strip()
        album = (raw.get(album_col) or "").strip() if album_col else ""
        dt = _parse_uts_or_date(raw.get(ts_col) or "")
        if artist and track and dt:
            rows.append(
                LastfmRow(artist=artist, album=album, track=track, played_at=dt)
            )
    return rows


async def process_lastfm_import(
    db: Database,
    user_id: str,
    csv_text: str,
    commit: bool = False,
) -> dict[str, Any]:
    """Preview or commit Last.fm CSV scrobbles for the authenticated user."""
    parsed = parse_lastfm_csv(csv_text)
    if not parsed:
        return {
            "total_parsed": 0,
            "new_plays": 0,
            "duplicates": 0,
            "orphan_reconciled": 0,
            "committed": commit,
        }

    new_plays = 0
    duplicates = 0
    orphan_reconciled = 0

    async with db.write_lock:
        async with db.connect() as conn:
            for item in parsed:
                win_start = (item.played_at - timedelta(seconds=120)).strftime(
                    "%Y-%m-%dT%H:%M:%SZ"
                )
                win_end = (item.played_at + timedelta(seconds=120)).strftime(
                    "%Y-%m-%dT%H:%M:%SZ"
                )
                norm_artist = normalize_text(item.artist)
                norm_track = normalize_text(item.track)

                # Fetch any play_events for this user in the ±120s window
                cur = await conn.execute(
                    """
                    SELECT pe.id AS play_id, pe.track_id, t.normalized_title,
                           t.is_orphaned, t.album_name, a.normalized_name AS artist_norm
                    FROM play_events pe
                    JOIN tracks t ON t.id = pe.track_id
                    LEFT JOIN track_artists ta ON ta.track_id = t.id AND ta.role = 'artist'
                    LEFT JOIN artists a ON a.id = ta.artist_id
                    WHERE pe.user_id = ?
                      AND pe.played_at_utc BETWEEN ? AND ?
                    """,
                    (user_id, win_start, win_end),
                )
                nearby = await cur.fetchall()

                matched_dup = False
                reconciled_track_id: int | None = None

                for nb in nearby:
                    if (
                        nb["normalized_title"] == norm_track
                        and nb["artist_norm"] == norm_artist
                    ):
                        matched_dup = True
                        if nb["is_orphaned"]:
                            reconciled_track_id = int(nb["track_id"])
                        break
                    if nb["is_orphaned"] and (
                        nb["normalized_title"] == norm_track
                        or nb["artist_norm"] == norm_artist
                    ):
                        reconciled_track_id = int(nb["track_id"])
                        matched_dup = True
                        break

                if matched_dup:
                    if reconciled_track_id is not None:
                        orphan_reconciled += 1
                        if commit:
                            await conn.execute(
                                """
                                UPDATE tracks
                                SET title = ?,
                                    normalized_title = ?,
                                    album_name = CASE WHEN album_name = '' THEN ? ELSE album_name END,
                                    is_orphaned = 0
                                WHERE id = ?
                                """,
                                (item.track, norm_track, item.album, reconciled_track_id),
                            )
                    else:
                        duplicates += 1
                    continue

                new_plays += 1
                if commit:
                    # Upsert artist
                    a_cur = await conn.execute(
                        "SELECT id FROM artists WHERE normalized_name = ?",
                        (norm_artist,),
                    )
                    a_row = await a_cur.fetchone()
                    if a_row:
                        artist_id = int(a_row["id"])
                    else:
                        ins_a = await conn.execute(
                            "INSERT INTO artists (name, normalized_name) VALUES (?, ?)",
                            (item.artist, norm_artist),
                        )
                        artist_id = int(ins_a.lastrowid)

                    # Find or create track
                    t_cur = await conn.execute(
                        """
                        SELECT t.id, t.duration_sec
                        FROM tracks t
                        JOIN track_artists ta ON ta.track_id = t.id
                        WHERE t.normalized_title = ? AND ta.artist_id = ?
                        LIMIT 1
                        """,
                        (norm_track, artist_id),
                    )
                    t_row = await t_cur.fetchone()
                    if t_row:
                        track_id = int(t_row["id"])
                        dur = t_row["duration_sec"] or 180
                    else:
                        ins_t = await conn.execute(
                            """
                            INSERT INTO tracks (
                                title, normalized_title, album_name, duration_sec, is_orphaned
                            )
                            VALUES (?, ?, ?, 180, 0)
                            """,
                            (item.track, norm_track, item.album),
                        )
                        track_id = int(ins_t.lastrowid)
                        await conn.execute(
                            "INSERT OR IGNORE INTO track_artists (track_id, artist_id, role) VALUES (?, ?, 'artist')",
                            (track_id, artist_id),
                        )
                        dur = 180

                    await conn.execute(
                        """
                        INSERT INTO play_events (
                            user_id, track_id, played_at_utc, play_duration_sec,
                            client_name, device_name, source, source_row_id, is_qualified
                        )
                        VALUES (?, ?, ?, ?, 'Last.fm', 'CSV Import', 'lastfm_csv', NULL, 1)
                        """,
                        (
                            user_id,
                            track_id,
                            item.played_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
                            dur,
                        ),
                    )

            if commit:
                await conn.commit()

    return {
        "total_parsed": len(parsed),
        "new_plays": new_plays,
        "duplicates": duplicates,
        "orphan_reconciled": orphan_reconciled,
        "committed": commit,
    }
