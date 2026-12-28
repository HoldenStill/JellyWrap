"""On-demand read-only Jellyfin ID resolver and SQLite backfill helper."""

from difflib import SequenceMatcher
from typing import Any

from app.db import Database
from app.services.jellyfin_client import JellyfinClient
from app.services.sync_worker import normalize_text


async def resolve_missing_ids(
    db: Database,
    jf_client: JellyfinClient,
    artist_ids: list[int] | None = None,
    track_ids: list[int] | None = None,
    album_names: list[str] | None = None,
    max_lookups: int = 25,
) -> dict[str, Any]:
    """Resolve missing Jellyfin artist/album/track IDs via read-only Jellyfin lookups."""
    cap = max(1, min(25, max_lookups))
    lookups_done = 0
    resolved_artists: list[dict[str, Any]] = []
    resolved_albums: list[dict[str, Any]] = []
    resolved_tracks: list[dict[str, Any]] = []

    # 1. Gather candidates needing resolution
    async with db.connect() as conn:
        if artist_ids:
            ph = ",".join("?" for _ in artist_ids)
            artist_rows = await (
                await conn.execute(
                    f"""
                    SELECT id, name, jellyfin_artist_id, musicbrainz_id, art_cache_key
                    FROM artists
                    WHERE id IN ({ph}) AND (jellyfin_artist_id IS NULL OR jellyfin_artist_id = '')
                    LIMIT ?
                    """,
                    [*artist_ids, cap],
                )
            ).fetchall()
        elif not track_ids and not album_names:
            artist_rows = await (
                await conn.execute(
                    """
                    SELECT id, name, jellyfin_artist_id, musicbrainz_id, art_cache_key
                    FROM artists
                    WHERE jellyfin_artist_id IS NULL OR jellyfin_artist_id = ''
                    ORDER BY id ASC
                    LIMIT ?
                    """,
                    (cap,),
                )
            ).fetchall()
        else:
            artist_rows = []

        if track_ids:
            ph = ",".join("?" for _ in track_ids)
            track_rows = await (
                await conn.execute(
                    f"""
                    SELECT t.id, t.title, t.album_name, t.jellyfin_item_id,
                           t.jellyfin_album_id, t.is_orphaned,
                           COALESCE(MIN(a.name), '') AS artist_name
                    FROM tracks t
                    LEFT JOIN track_artists ta ON ta.track_id = t.id AND ta.role = 'artist'
                    LEFT JOIN artists a ON a.id = ta.artist_id
                    WHERE t.id IN ({ph})
                      AND (t.jellyfin_item_id IS NULL OR t.jellyfin_album_id IS NULL OR t.is_orphaned = 1)
                    GROUP BY t.id
                    LIMIT ?
                    """,
                    [*track_ids, cap],
                )
            ).fetchall()
        elif not artist_ids and not album_names:
            track_rows = await (
                await conn.execute(
                    """
                    SELECT t.id, t.title, t.album_name, t.jellyfin_item_id,
                           t.jellyfin_album_id, t.is_orphaned,
                           COALESCE(MIN(a.name), '') AS artist_name
                    FROM tracks t
                    LEFT JOIN track_artists ta ON ta.track_id = t.id AND ta.role = 'artist'
                    LEFT JOIN artists a ON a.id = ta.artist_id
                    WHERE t.jellyfin_item_id IS NULL OR t.is_orphaned = 1
                    GROUP BY t.id
                    ORDER BY t.id ASC
                    LIMIT ?
                    """,
                    (cap,),
                )
            ).fetchall()
        else:
            track_rows = []

        if album_names:
            ph = ",".join("?" for _ in album_names)
            album_rows = await (
                await conn.execute(
                    f"""
                    SELECT t.album_name, COALESCE(MIN(a.name), '') AS artist_name
                    FROM tracks t
                    LEFT JOIN track_artists ta ON ta.track_id = t.id AND ta.role = 'artist'
                    LEFT JOIN artists a ON a.id = ta.artist_id
                    WHERE t.album_name IN ({ph})
                      AND (t.jellyfin_album_id IS NULL OR t.jellyfin_album_id = '')
                    GROUP BY t.album_name
                    LIMIT ?
                    """,
                    [*album_names, cap],
                )
            ).fetchall()
        else:
            album_rows = []

    # 2. Perform read-only Jellyfin lookups (outside DB write_lock)
    artist_updates: list[tuple[str, str | None, str | None, int]] = []
    for ar in artist_rows:
        if lookups_done >= cap:
            break
        lookups_done += 1
        dto = await jf_client.get_artist_by_name(ar["name"])
        if dto and dto.get("Id"):
            jf_aid = str(dto["Id"])
            mbid = (dto.get("ProviderIds") or {}).get("MusicBrainzArtist")
            has_primary = bool((dto.get("ImageTags") or {}).get("Primary"))
            art_k = f"item_{jf_aid}" if has_primary else None
            artist_updates.append((jf_aid, mbid, art_k, int(ar["id"])))
            resolved_artists.append(
                {
                    "artist_id": ar["id"],
                    "name": ar["name"],
                    "jellyfin_artist_id": jf_aid,
                    "musicbrainz_id": mbid or ar["musicbrainz_id"],
                }
            )

    album_updates: list[tuple[str, str]] = []
    for al in album_rows:
        if lookups_done >= cap:
            break
        lookups_done += 1
        dto = await jf_client.get_album_by_name(
            al["album_name"], artist_name=al["artist_name"] or None
        )
        if dto and dto.get("Id"):
            jf_alb_id = str(dto["Id"])
            album_updates.append((jf_alb_id, al["album_name"]))
            resolved_albums.append(
                {
                    "album_name": al["album_name"],
                    "artist_name": al["artist_name"],
                    "jellyfin_album_id": jf_alb_id,
                }
            )

    track_updates: list[tuple[str, str | None, str | None, int | None, int | None, int]] = []
    for tr in track_rows:
        if lookups_done >= cap:
            break
        lookups_done += 1
        query = f"{tr['title']} {tr['artist_name']}".strip()
        candidates = await jf_client.search_audio_items(query, limit=10)
        norm_title = normalize_text(tr["title"])
        norm_artist = normalize_text(tr["artist_name"])

        best_item: dict[str, Any] | None = None
        best_score = 0.0
        for item in candidates:
            cand_title = normalize_text(item.get("Name") or "")
            cand_artists = [
                normalize_text(a)
                for a in (list(item.get("Artists") or []) + ([item["AlbumArtist"]] if item.get("AlbumArtist") else []))
                if a
            ]
            t_score = SequenceMatcher(None, norm_title, cand_title).ratio()
            a_score = (
                max((SequenceMatcher(None, norm_artist, ca).ratio() for ca in cand_artists), default=0.0)
                if norm_artist and cand_artists
                else 0.5
            )
            score = 0.65 * t_score + 0.35 * a_score
            if score > best_score and score >= 0.80:
                best_score = score
                best_item = item

        if best_item and best_item.get("Id"):
            jf_iid = str(best_item["Id"])
            jf_alb_id = str(best_item["AlbumId"]) if best_item.get("AlbumId") else None
            mbid = (best_item.get("ProviderIds") or {}).get("MusicBrainzTrack")
            ticks = best_item.get("RunTimeTicks") or 0
            dur_sec = int(ticks // 10_000_000) if ticks else None
            rel_year = best_item.get("ProductionYear")
            track_updates.append((jf_iid, jf_alb_id, mbid, dur_sec, rel_year, int(tr["id"])))
            resolved_tracks.append(
                {
                    "track_id": tr["id"],
                    "title": tr["title"],
                    "jellyfin_item_id": jf_iid,
                    "jellyfin_album_id": jf_alb_id,
                    "musicbrainz_id": mbid,
                    "match_score": round(best_score, 3),
                }
            )

    # 3. Persist updates in a single short-lived transaction
    if artist_updates or album_updates or track_updates:
        async with db.write_lock:
            async with db.connect() as conn:
                for jf_aid, mbid, art_k, aid in artist_updates:
                    await conn.execute(
                        """
                        UPDATE artists
                        SET jellyfin_artist_id = COALESCE(jellyfin_artist_id, ?),
                            musicbrainz_id = COALESCE(musicbrainz_id, ?),
                            art_cache_key = COALESCE(art_cache_key, ?)
                        WHERE id = ?
                        """,
                        (jf_aid, mbid, art_k, aid),
                    )
                for jf_alb_id, alb_name in album_updates:
                    await conn.execute(
                        """
                        UPDATE tracks
                        SET jellyfin_album_id = COALESCE(jellyfin_album_id, ?)
                        WHERE album_name = ?
                        """,
                        (jf_alb_id, alb_name),
                    )
                for jf_iid, jf_alb_id, mbid, dur_sec, rel_year, tid in track_updates:
                    # Guard UNIQUE constraint on jellyfin_item_id
                    existing = await (
                        await conn.execute(
                            "SELECT id FROM tracks WHERE jellyfin_item_id = ? AND id != ?",
                            (jf_iid, tid),
                        )
                    ).fetchone()
                    if existing:
                        await conn.execute(
                            """
                            UPDATE tracks
                            SET jellyfin_album_id = COALESCE(jellyfin_album_id, ?),
                                musicbrainz_id = COALESCE(musicbrainz_id, ?)
                            WHERE id = ?
                            """,
                            (jf_alb_id, mbid, tid),
                        )
                    else:
                        await conn.execute(
                            """
                            UPDATE tracks
                            SET jellyfin_item_id = ?,
                                jellyfin_album_id = COALESCE(jellyfin_album_id, ?),
                                musicbrainz_id = COALESCE(musicbrainz_id, ?),
                                duration_sec = COALESCE(duration_sec, ?),
                                release_year = COALESCE(release_year, ?),
                                is_orphaned = 0
                            WHERE id = ?
                            """,
                            (jf_iid, jf_alb_id, mbid, dur_sec, rel_year, tid),
                        )
                await conn.commit()

    return {
        "lookups_performed": lookups_done,
        "resolved_artists": resolved_artists,
        "resolved_albums": resolved_albums,
        "resolved_tracks": resolved_tracks,
    }
