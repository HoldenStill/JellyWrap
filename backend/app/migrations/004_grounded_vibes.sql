-- Grounded artist tag source cache and upgraded artist_vibes columns

CREATE TABLE IF NOT EXISTS artist_tag_sources (
    artist_id INTEGER PRIMARY KEY,
    musicbrainz_genres_json TEXT NOT NULL DEFAULT '[]',
    musicbrainz_tags_json TEXT NOT NULL DEFAULT '[]',
    lastfm_tags_json TEXT NOT NULL DEFAULT '[]',
    fetched_at TEXT NOT NULL,
    FOREIGN KEY (artist_id) REFERENCES artists(id) ON DELETE CASCADE
);

ALTER TABLE artist_vibes ADD COLUMN primary_genres_json TEXT NOT NULL DEFAULT '[]';
ALTER TABLE artist_vibes ADD COLUMN grounding_source TEXT NOT NULL DEFAULT 'legacy';
ALTER TABLE artist_vibes ADD COLUMN confidence REAL;
ALTER TABLE artist_vibes ADD COLUMN manually_locked INTEGER NOT NULL DEFAULT 0;
ALTER TABLE artist_vibes ADD COLUMN prompt_version INTEGER NOT NULL DEFAULT 1;

CREATE INDEX IF NOT EXISTS idx_artist_vibes_grounding
    ON artist_vibes(grounding_source, prompt_version);

CREATE INDEX IF NOT EXISTS idx_artist_vibes_confidence
    ON artist_vibes(confidence);
