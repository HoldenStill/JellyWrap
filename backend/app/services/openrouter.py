"""Direct OpenRouter integration for grounded artist genre/vibe tagging and Wrapped copy."""

import json
from typing import Any

import httpx

from app.config import Settings
from app.db import Database
from app.services.tag_grounding import fetch_and_cache_artist_tags

CURRENT_PROMPT_VERSION = 2

CONTROLLED_MOODS = [
    # Original 10 moods (kept for full backward compatibility)
    "melancholic",
    "energetic",
    "atmospheric",
    "aggressive",
    "warm",
    "nocturnal",
    "triumphant",
    "introspective",
    "groovy",
    "nostalgic",
    # Added in v2 for sharper emotional separation
    "dreamy",
    "serene",
    "anxious",
    "abrasive",
    "hypnotic",
    "playful",
    "psychedelic",
    "romantic",
]

DEFAULT_WRAPPED_COPY: dict[str, dict[str, str]] = {
    "intro": {
        "headline": "Your Year in Sound",
        "subtext": "Every late-night rabbit hole, morning commute, and album on repeat.",
    },
    "top_artist": {
        "headline": "Your Unstoppable Obsession",
        "subtext": "One artist defined your rotation more than anyone else.",
    },
    "top_tracks": {
        "headline": "The Heavy Rotation",
        "subtext": "The five tracks you couldn't stop replaying.",
    },
    "listening_clock": {
        "headline": "Your Listening Persona",
        "subtext": "When the music hits hardest in your daily rhythm.",
    },
    "vibe_trajectory": {
        "headline": "Your Sonic Aura",
        "subtext": "How your energy and mood evolved across the period.",
    },
}

VIBE_RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "json_schema",
    "json_schema": {
        "name": "artist_vibe_batch_v2",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {
                "artists": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "artist_id": {"type": "integer"},
                            "primary_genres": {
                                "type": "array",
                                "items": {"type": "string"},
                            },
                            "subgenres": {
                                "type": "array",
                                "items": {"type": "string"},
                            },
                            "moods": {
                                "type": "array",
                                "items": {"type": "string", "enum": CONTROLLED_MOODS},
                            },
                            "energy": {"type": "integer", "minimum": 1, "maximum": 5},
                            "valence": {"type": "integer", "minimum": 1, "maximum": 5},
                            "confidence": {"type": "number", "minimum": 0, "maximum": 1},
                            "vibe_summary": {"type": "string"},
                        },
                        "required": [
                            "artist_id",
                            "primary_genres",
                            "subgenres",
                            "moods",
                            "energy",
                            "valence",
                            "confidence",
                            "vibe_summary",
                        ],
                        "additionalProperties": False,
                    },
                }
            },
            "required": ["artists"],
            "additionalProperties": False,
        },
    },
}

TAGGING_SYSTEM_PROMPT = """You are an expert music taxonomist and critic returning strict JSON.

GENRE & SUBGENRE RULES (HIGHEST PRIORITY):
1. Trust evidence in this exact priority order:
   musicbrainz_genres > lastfm_tags (higher count = stronger) > web search context > jellyfin_genres.
2. primary_genres: 1-3 canonical core genres (Title Case, e.g. "Alternative Metal", "Post-Rock", "Trip-Hop", "Indie Folk", "French House", "Future Garage").
3. subgenres: 1-5 specific subgenres/styles grounded in the provided tags or established discography. Do NOT repeat primary_genres verbatim. Do NOT invent obscure micro-genres unsupported by evidence.
4. Normalize casing and aliases consistently: "Hip-Hop" (not "hip hop"), "R&B" (not "rnb"), "Post-Rock", "Lo-Fi", "Synth-Pop", "Shoegaze", "Nu Metal". Drop junk folksonomy tags ("seen live", "favorites", etc.).

MOOD RULES:
Pick 1-3 moods ONLY from the allowed enum. Do NOT default everything to "atmospheric" or "introspective".

ENERGY CALIBRATION RUBRIC (1-5):
1 = Ambient, drone, sleep, soft solo piano (e.g. Brian Eno, Stars of the Lid)
2 = Mellow, nocturnal, downtempo, sparse acoustic (e.g. Burial, Cigarettes After Sex, Nick Drake)
3 = Mid-tempo rock, dream pop, hip-hop, art pop (e.g. Radiohead, Fleetwood Mac, Kendrick Lamar)
4 = Driving, upbeat, danceable, energetic rock/electronic (e.g. Daft Punk, Arctic Monkeys, Deftones)
5 = Relentless, extreme, maximalist, abrasive (e.g. Meshuggah, Death Grips, Converge)

VALENCE CALIBRATION RUBRIC (1-5):
1 = Bleak, despairing, ominous, tragic
2 = Melancholic, bittersweet, brooding, somber
3 = Neutral, contemplative, hypnotic, mixed tension
4 = Warm, hopeful, groovy, playful, uplifting
5 = Euphoric, ecstatic, celebratory, jubilant

CONFIDENCE (0.0-1.0):
Return >= 0.8 when MusicBrainz/Last.fm tags clearly corroborate the artist's sound; return < 0.6 if you are unsure, the artist is very obscure/local, or provided tags are empty/conflicting."""


async def seed_default_copy_cache(db: Database) -> None:
    """Ensure default Wrapped copy phrases exist in llm_copy_cache."""
    async with db.write_lock:
        async with db.connect() as conn:
            for key, payload in DEFAULT_WRAPPED_COPY.items():
                await conn.execute(
                    """
                    INSERT OR IGNORE INTO llm_copy_cache (template_key, copy_json, generated_at)
                    VALUES (?, ?, strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
                    """,
                    (key, json.dumps(payload)),
                )
            await conn.commit()


def _compose_grounding_source(
    has_mb: bool, has_lfm: bool, used_web: bool
) -> str:
    parts: list[str] = []
    if has_mb:
        parts.append("mb")
    if has_lfm:
        parts.append("lfm")
    if used_web:
        parts.append("web")
    if not parts:
        return "llm_only"
    parts.append("llm")
    return "+".join(parts)


async def _gather_artists_for_tagging(
    db: Database,
    *,
    mode: str = "untagged",
    artist_ids: list[int] | None = None,
    limit: int = 8,
) -> list[dict[str, Any]]:
    """Select artists ordered by total listening minutes with play-weighted albums & top tracks."""
    safe_limit = max(1, min(50, int(limit)))
    async with db.connect() as conn:
        if mode == "artist_ids" and artist_ids:
            ph = ",".join("?" for _ in artist_ids)
            rows = await (
                await conn.execute(
                    f"""
                    SELECT a.id, a.name, a.musicbrainz_id
                    FROM artists a
                    LEFT JOIN track_artists ta ON ta.artist_id = a.id AND ta.role = 'artist'
                    LEFT JOIN play_events pe ON pe.track_id = ta.track_id AND pe.is_qualified = 1
                    WHERE a.id IN ({ph})
                    GROUP BY a.id
                    ORDER BY COALESCE(SUM(pe.play_duration_sec), 0) DESC, a.id ASC
                    LIMIT ?
                    """,
                    [*artist_ids, safe_limit],
                )
            ).fetchall()
        elif mode == "upgrade_legacy":
            rows = await (
                await conn.execute(
                    """
                    SELECT a.id, a.name, a.musicbrainz_id
                    FROM artists a
                    JOIN artist_vibes av ON av.artist_id = a.id
                    LEFT JOIN track_artists ta ON ta.artist_id = a.id AND ta.role = 'artist'
                    LEFT JOIN play_events pe ON pe.track_id = ta.track_id AND pe.is_qualified = 1
                    WHERE av.manually_locked = 0
                      AND (av.prompt_version < ? OR av.grounding_source = 'legacy')
                    GROUP BY a.id
                    ORDER BY COALESCE(SUM(pe.play_duration_sec), 0) DESC, a.id ASC
                    LIMIT ?
                    """,
                    (CURRENT_PROMPT_VERSION, safe_limit),
                )
            ).fetchall()
        else:
            rows = await (
                await conn.execute(
                    """
                    SELECT a.id, a.name, a.musicbrainz_id
                    FROM artists a
                    LEFT JOIN artist_vibes av ON av.artist_id = a.id
                    LEFT JOIN track_artists ta ON ta.artist_id = a.id AND ta.role = 'artist'
                    LEFT JOIN play_events pe ON pe.track_id = ta.track_id AND pe.is_qualified = 1
                    WHERE av.artist_id IS NULL
                    GROUP BY a.id
                    ORDER BY COALESCE(SUM(pe.play_duration_sec), 0) DESC, a.id ASC
                    LIMIT ?
                    """,
                    (safe_limit,),
                )
            ).fetchall()

        batch: list[dict[str, Any]] = []
        for r in rows:
            aid = int(r["id"])
            album_rows = await (
                await conn.execute(
                    """
                    SELECT t.album_name, MIN(t.release_year) AS release_year,
                           COALESCE(SUM(pe.play_duration_sec), 0) AS played_sec
                    FROM tracks t
                    JOIN track_artists ta ON ta.track_id = t.id
                    LEFT JOIN play_events pe ON pe.track_id = t.id AND pe.is_qualified = 1
                    WHERE ta.artist_id = ? AND t.is_orphaned = 0 AND t.album_name != ''
                    GROUP BY t.album_name
                    ORDER BY played_sec DESC, release_year DESC
                    LIMIT 5
                    """,
                    (aid,),
                )
            ).fetchall()
            track_rows = await (
                await conn.execute(
                    """
                    SELECT t.title, t.genres_json, t.release_year,
                           COALESCE(SUM(pe.play_duration_sec), 0) AS played_sec
                    FROM tracks t
                    JOIN track_artists ta ON ta.track_id = t.id
                    LEFT JOIN play_events pe ON pe.track_id = t.id AND pe.is_qualified = 1
                    WHERE ta.artist_id = ? AND t.is_orphaned = 0
                    GROUP BY t.id
                    ORDER BY played_sec DESC, t.id ASC
                    LIMIT 8
                    """,
                    (aid,),
                )
            ).fetchall()
            albums = [ar["album_name"] for ar in album_rows if ar["album_name"]]
            top_tracks = [tr["title"] for tr in track_rows if tr["title"]]
            years = sorted(
                {
                    y
                    for y in (
                        [ar["release_year"] for ar in album_rows]
                        + [tr["release_year"] for tr in track_rows]
                    )
                    if y
                }
            )
            genres: list[str] = []
            for tr in track_rows:
                try:
                    for g in json.loads(tr["genres_json"] or "[]"):
                        if g and g not in genres:
                            genres.append(g)
                except Exception:
                    pass
            batch.append(
                {
                    "artist_id": aid,
                    "name": r["name"],
                    "musicbrainz_id": r["musicbrainz_id"],
                    "albums": albums[:5],
                    "top_tracks": top_tracks[:8],
                    "release_years": years[:6],
                    "jellyfin_genres": genres[:8],
                }
            )
        return batch


async def call_openrouter_vibes(
    batch: list[dict[str, Any]],
    settings: Settings,
    *,
    use_web_search: bool = False,
    http_client: httpx.AsyncClient | None = None,
) -> list[dict[str, Any]]:
    """Call OpenRouter with genre-first rubric, strict JSON schema, and optional web search."""
    if use_web_search:
        prompt = (
            "Search the web to verify this artist's accurate core genres, specific subgenres, "
            "and overall sonic mood/energy/valence before answering. Return strict JSON using ONLY "
            f"the allowed moods {CONTROLLED_MOODS}.\n\nArtist:\n{json.dumps(batch)}"
        )
    else:
        prompt = (
            "Classify each artist using the provided MusicBrainz genres, Last.fm weighted tags, "
            "most-played albums/tracks, and Jellyfin genres. Return strict JSON using ONLY the "
            f"allowed moods {CONTROLLED_MOODS}.\n\nArtists:\n{json.dumps(batch)}"
        )

    payload: dict[str, Any] = {
        "model": settings.openrouter_model,
        "messages": [
            {"role": "system", "content": TAGGING_SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ],
        "response_format": VIBE_RESPONSE_SCHEMA,
        "provider": {"require_parameters": True},
        "plugins": [{"id": "response-healing"}],
    }
    if use_web_search:
        payload["tools"] = [{"type": "openrouter:web_search"}]

    headers = {
        "Authorization": f"Bearer {settings.openrouter_api_key}",
        "Content-Type": "application/json",
    }

    if http_client is not None:
        resp = await http_client.post(
            "https://openrouter.ai/api/v1/chat/completions",
            headers=headers,
            json=payload,
        )
        resp.raise_for_status()
        data = resp.json()
    else:
        async with httpx.AsyncClient(timeout=60.0) as client:
            resp = await client.post(
                "https://openrouter.ai/api/v1/chat/completions",
                headers=headers,
                json=payload,
            )
            resp.raise_for_status()
            data = resp.json()

    content = data["choices"][0]["message"]["content"]
    parsed = json.loads(content) if isinstance(content, str) else content
    return list(parsed.get("artists") or [])


def _dedupe_clean_strings(items: list[Any], limit: int) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for raw in items:
        s = str(raw).strip()
        if not s:
            continue
        low = s.lower()
        if low not in seen:
            seen.add(low)
            out.append(s)
        if len(out) >= limit:
            break
    return out


async def tag_untagged_artists(
    db: Database,
    settings: Settings,
    batch_size: int | None = None,
    *,
    mode: str = "untagged",
    artist_ids: list[int] | None = None,
    force_refresh_sources: bool = False,
    http_client: httpx.AsyncClient | None = None,
    grounding_http_client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """Tag untagged/legacy/selected artists using MB+Last.fm grounding and optional web fallback."""
    if not settings.openrouter_api_key:
        return {"status": "skipped", "reason": "OPENROUTER_API_KEY not configured", "tagged": 0}

    effective_batch = batch_size if batch_size is not None else settings.vibe_batch_size
    raw_batch = await _gather_artists_for_tagging(
        db, mode=mode, artist_ids=artist_ids, limit=effective_batch
    )
    if not raw_batch:
        return {"status": "ok", "mode": mode, "tagged": 0, "web_fallbacks": 0}

    # Fetch and cache MusicBrainz & Last.fm tags outside DB write_lock
    tag_sources = await fetch_and_cache_artist_tags(
        db,
        raw_batch,
        settings,
        force_refresh=force_refresh_sources,
        http_client=grounding_http_client,
    )

    enriched_batch: list[dict[str, Any]] = []
    source_flags: dict[int, tuple[bool, bool]] = {}
    batch_by_id: dict[int, dict[str, Any]] = {}
    for item in raw_batch:
        aid = int(item["artist_id"])
        src = tag_sources.get(aid) or {}
        mb_genres = src.get("musicbrainz_genres") or []
        mb_tags = src.get("musicbrainz_tags") or []
        lfm_tags = src.get("lastfm_tags") or []
        has_mb = bool(mb_genres or mb_tags)
        has_lfm = bool(lfm_tags)
        source_flags[aid] = (has_mb, has_lfm)
        enriched = {
            "artist_id": aid,
            "name": item["name"],
            "albums": item["albums"],
            "top_tracks": item["top_tracks"],
            "release_years": item["release_years"],
            "jellyfin_genres": item["jellyfin_genres"],
            "musicbrainz_genres": mb_genres,
            "musicbrainz_tags": mb_tags,
            "lastfm_tags": lfm_tags,
        }
        enriched_batch.append(enriched)
        batch_by_id[aid] = enriched

    results = await call_openrouter_vibes(
        enriched_batch, settings, use_web_search=False, http_client=http_client
    )
    results_by_id: dict[int, dict[str, Any]] = {
        int(item["artist_id"]): item for item in results if "artist_id" in item
    }

    # Confidence-gated single-artist web-search fallback for ungrounded or low-confidence artists
    web_used_ids: set[int] = set()
    if settings.openrouter_web_fallback and settings.openrouter_web_max_per_run > 0:
        for aid, item in list(results_by_id.items()):
            if len(web_used_ids) >= settings.openrouter_web_max_per_run:
                break
            has_mb, has_lfm = source_flags.get(aid, (False, False))
            conf = float(item.get("confidence", 0.5))
            needs_web = (not has_mb and not has_lfm) or conf < 0.6
            if not needs_web or aid not in batch_by_id:
                continue
            try:
                web_res = await call_openrouter_vibes(
                    [batch_by_id[aid]],
                    settings,
                    use_web_search=True,
                    http_client=http_client,
                )
                for wr in web_res:
                    if int(wr.get("artist_id", -1)) == aid:
                        results_by_id[aid] = wr
                        web_used_ids.add(aid)
                        break
            except Exception:
                # Keep first-pass result gracefully if web search fails
                continue

    valid_moods = set(CONTROLLED_MOODS)
    tagged = 0

    async with db.write_lock:
        async with db.connect() as conn:
            for aid, item in results_by_id.items():
                primary_genres = _dedupe_clean_strings(
                    item.get("primary_genres") or [], limit=3
                )
                primary_lower = {g.lower() for g in primary_genres}
                subgenres = [
                    s
                    for s in _dedupe_clean_strings(item.get("subgenres") or [], limit=6)
                    if s.lower() not in primary_lower
                ][:5]
                moods = [m for m in (item.get("moods") or []) if m in valid_moods][:3]
                energy = max(1, min(5, int(item.get("energy", 3))))
                valence = max(1, min(5, int(item.get("valence", 3))))
                confidence = max(0.0, min(1.0, float(item.get("confidence", 0.7))))
                summary = str(item.get("vibe_summary", ""))[:300]
                has_mb, has_lfm = source_flags.get(aid, (False, False))
                grounding_src = _compose_grounding_source(
                    has_mb, has_lfm, aid in web_used_ids
                )

                await conn.execute(
                    """
                    INSERT OR REPLACE INTO artist_vibes (
                        artist_id, primary_genres_json, moods_json, subgenres_json,
                        energy, valence, confidence, grounding_source,
                        manually_locked, prompt_version, vibe_summary, model_used, tagged_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
                    """,
                    (
                        aid,
                        json.dumps(primary_genres),
                        json.dumps(moods),
                        json.dumps(subgenres),
                        energy,
                        valence,
                        confidence,
                        grounding_src,
                        CURRENT_PROMPT_VERSION,
                        summary,
                        settings.openrouter_model,
                    ),
                )
                tagged += 1
            await conn.commit()

    return {
        "status": "ok",
        "mode": mode,
        "tagged": tagged,
        "web_fallbacks": len(web_used_ids),
    }


WRAPPED_COPY_SCHEMA: dict[str, Any] = {
    "type": "json_schema",
    "json_schema": {
        "name": "personalized_wrapped_copy",
        "strict": True,
        "schema": {
            "type": "object",
            "properties": {
                "headline": {"type": "string"},
                "tagline": {"type": "string"},
                "narrative": {"type": "string"},
            },
            "required": ["headline", "tagline", "narrative"],
            "additionalProperties": False,
        },
    },
}


async def generate_personalized_wrapped_copy(
    stats_summary: dict[str, Any],
    settings: Settings,
    http_client: httpx.AsyncClient | None = None,
) -> dict[str, str] | None:
    """Generate a short personalized Wrapped headline/tagline/narrative via OpenRouter."""
    if not settings.openrouter_api_key:
        return None

    prompt = (
        "Write a punchy, personalized music Wrapped summary for this listener. "
        "Keep headline under 8 words, tagline under 16 words, and narrative 1-2 sentences.\n\n"
        f"Stats:\n{json.dumps(stats_summary)}"
    )
    payload = {
        "model": settings.openrouter_model,
        "messages": [
            {
                "role": "system",
                "content": "You are a witty music editor returning strict JSON.",
            },
            {"role": "user", "content": prompt},
        ],
        "response_format": WRAPPED_COPY_SCHEMA,
        "provider": {"require_parameters": True},
        "plugins": [{"id": "response-healing"}],
    }
    headers = {
        "Authorization": f"Bearer {settings.openrouter_api_key}",
        "Content-Type": "application/json",
    }

    if http_client is not None:
        resp = await http_client.post(
            "https://openrouter.ai/api/v1/chat/completions",
            headers=headers,
            json=payload,
        )
        resp.raise_for_status()
        data = resp.json()
    else:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(
                "https://openrouter.ai/api/v1/chat/completions",
                headers=headers,
                json=payload,
            )
            resp.raise_for_status()
            data = resp.json()

    content = data["choices"][0]["message"]["content"]
    parsed = json.loads(content) if isinstance(content, str) else content
    return {
        "headline": str(parsed.get("headline", ""))[:120],
        "tagline": str(parsed.get("tagline", ""))[:200],
        "narrative": str(parsed.get("narrative", ""))[:400],
    }
