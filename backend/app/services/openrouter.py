"""Direct OpenRouter integration for batch artist vibe tagging and shared Wrapped copy."""

import json
from typing import Any

import httpx

from app.config import Settings
from app.db import Database

CONTROLLED_MOODS = [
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
        "name": "artist_vibe_batch",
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
                            "moods": {
                                "type": "array",
                                "items": {"type": "string", "enum": CONTROLLED_MOODS},
                            },
                            "subgenres": {
                                "type": "array",
                                "items": {"type": "string"},
                            },
                            "energy": {"type": "integer", "minimum": 1, "maximum": 5},
                            "valence": {"type": "integer", "minimum": 1, "maximum": 5},
                            "vibe_summary": {"type": "string"},
                        },
                        "required": [
                            "artist_id",
                            "moods",
                            "subgenres",
                            "energy",
                            "valence",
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


async def _gather_untagged_artists(
    db: Database, limit: int = 25
) -> list[dict[str, Any]]:
    async with db.connect() as conn:
        rows = await (
            await conn.execute(
                """
                SELECT a.id, a.name
                FROM artists a
                LEFT JOIN artist_vibes av ON av.artist_id = a.id
                WHERE av.artist_id IS NULL
                ORDER BY a.id ASC
                LIMIT ?
                """,
                (limit,),
            )
        ).fetchall()

        batch: list[dict[str, Any]] = []
        for r in rows:
            t_rows = await (
                await conn.execute(
                    """
                    SELECT DISTINCT t.album_name, t.release_year, t.genres_json
                    FROM tracks t
                    JOIN track_artists ta ON ta.track_id = t.id
                    WHERE ta.artist_id = ? AND t.is_orphaned = 0
                    LIMIT 5
                    """,
                    (r["id"],),
                )
            ).fetchall()
            albums = [tr["album_name"] for tr in t_rows if tr["album_name"]]
            years = sorted({tr["release_year"] for tr in t_rows if tr["release_year"]})
            genres: list[str] = []
            for tr in t_rows:
                try:
                    for g in json.loads(tr["genres_json"] or "[]"):
                        if g not in genres:
                            genres.append(g)
                except Exception:
                    pass
            batch.append(
                {
                    "artist_id": r["id"],
                    "name": r["name"],
                    "albums": albums[:5],
                    "release_years": years[:5],
                    "genres": genres[:6],
                }
            )
        return batch


async def call_openrouter_vibes(
    batch: list[dict[str, Any]],
    settings: Settings,
    http_client: httpx.AsyncClient | None = None,
) -> list[dict[str, Any]]:
    """Call OpenRouter with structured JSON schema + response-healing."""
    prompt = (
        "Classify each music artist using ONLY the allowed moods "
        f"{CONTROLLED_MOODS}. Return 1-3 moods, 1-4 concise subgenres, "
        "energy (1=ambient/calm to 5=intense), valence (1=dark/sad to 5=euphoric), "
        "and a 1-sentence vibe_summary.\n\nArtists:\n"
        + json.dumps(batch)
    )
    payload = {
        "model": settings.openrouter_model,
        "messages": [
            {
                "role": "system",
                "content": "You are a musicologist returning strict JSON.",
            },
            {"role": "user", "content": prompt},
        ],
        "response_format": VIBE_RESPONSE_SCHEMA,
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
        async with httpx.AsyncClient(timeout=45.0) as client:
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


async def tag_untagged_artists(
    db: Database,
    settings: Settings,
    batch_size: int = 25,
    http_client: httpx.AsyncClient | None = None,
) -> dict[str, Any]:
    """Tag up to batch_size untagged artists via OpenRouter, degrading gracefully if unset."""
    if not settings.openrouter_api_key:
        return {"status": "skipped", "reason": "OPENROUTER_API_KEY not configured", "tagged": 0}

    batch = await _gather_untagged_artists(db, limit=batch_size)
    if not batch:
        return {"status": "ok", "tagged": 0}

    results = await call_openrouter_vibes(batch, settings, http_client=http_client)
    valid_moods = set(CONTROLLED_MOODS)
    tagged = 0

    async with db.write_lock:
        async with db.connect() as conn:
            for item in results:
                aid = int(item["artist_id"])
                moods = [m for m in item.get("moods", []) if m in valid_moods][:3]
                subgenres = [str(s) for s in item.get("subgenres", [])][:5]
                energy = max(1, min(5, int(item.get("energy", 3))))
                valence = max(1, min(5, int(item.get("valence", 3))))
                summary = str(item.get("vibe_summary", ""))[:300]
                await conn.execute(
                    """
                    INSERT OR REPLACE INTO artist_vibes (
                        artist_id, moods_json, subgenres_json, energy, valence,
                        vibe_summary, model_used, tagged_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
                    """,
                    (
                        aid,
                        json.dumps(moods),
                        json.dumps(subgenres),
                        energy,
                        valence,
                        summary,
                        settings.openrouter_model,
                    ),
                )
                tagged += 1
            await conn.commit()

    return {"status": "ok", "tagged": tagged}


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
