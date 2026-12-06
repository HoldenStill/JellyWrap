-- Initial JellyWrap SQLite schema

CREATE TABLE IF NOT EXISTS users (
    jellyfin_user_id TEXT PRIMARY KEY,
    username TEXT NOT NULL,
    display_name TEXT NOT NULL,
    is_admin INTEGER NOT NULL DEFAULT 0,
    timezone TEXT NOT NULL DEFAULT 'UTC',
    min_play_sec INTEGER NOT NULL DEFAULT 30,
    allow_shared_blend INTEGER NOT NULL DEFAULT 0,
    last_login_at TEXT
);

CREATE TABLE IF NOT EXISTS artists (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    normalized_name TEXT NOT NULL UNIQUE,
    musicbrainz_id TEXT,
    art_cache_key TEXT
);

CREATE TABLE IF NOT EXISTS tracks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    jellyfin_item_id TEXT UNIQUE,
    title TEXT NOT NULL,
    normalized_title TEXT NOT NULL DEFAULT '',
    album_name TEXT NOT NULL DEFAULT '',
    duration_sec INTEGER,
    release_year INTEGER,
    genres_json TEXT NOT NULL DEFAULT '[]',
    musicbrainz_id TEXT,
    art_cache_key TEXT,
    is_orphaned INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS track_artists (
    track_id INTEGER NOT NULL,
    artist_id INTEGER NOT NULL,
    role TEXT NOT NULL DEFAULT 'artist',
    PRIMARY KEY (track_id, artist_id, role),
    FOREIGN KEY (track_id) REFERENCES tracks(id) ON DELETE CASCADE,
    FOREIGN KEY (artist_id) REFERENCES artists(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS play_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL,
    track_id INTEGER NOT NULL,
    played_at_utc TEXT NOT NULL,
    play_duration_sec INTEGER NOT NULL DEFAULT 0,
    client_name TEXT NOT NULL DEFAULT '',
    device_name TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL,
    source_row_id INTEGER,
    is_qualified INTEGER NOT NULL DEFAULT 1,
    FOREIGN KEY (user_id) REFERENCES users(jellyfin_user_id) ON DELETE CASCADE,
    FOREIGN KEY (track_id) REFERENCES tracks(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS artist_vibes (
    artist_id INTEGER PRIMARY KEY,
    moods_json TEXT NOT NULL DEFAULT '[]',
    subgenres_json TEXT NOT NULL DEFAULT '[]',
    energy INTEGER NOT NULL DEFAULT 3,
    valence INTEGER NOT NULL DEFAULT 3,
    vibe_summary TEXT NOT NULL DEFAULT '',
    model_used TEXT NOT NULL DEFAULT '',
    tagged_at TEXT NOT NULL,
    FOREIGN KEY (artist_id) REFERENCES artists(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS wrapped_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id TEXT NOT NULL,
    period_key TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    generated_at TEXT NOT NULL,
    UNIQUE (user_id, period_key),
    FOREIGN KEY (user_id) REFERENCES users(jellyfin_user_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS llm_copy_cache (
    template_key TEXT PRIMARY KEY,
    copy_json TEXT NOT NULL,
    generated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sync_state (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- Indexes for multi-user time-range queries, deduplication, and joins
CREATE INDEX IF NOT EXISTS idx_play_events_user_time
    ON play_events(user_id, played_at_utc);

CREATE INDEX IF NOT EXISTS idx_play_events_user_track_time
    ON play_events(user_id, track_id, played_at_utc);

CREATE UNIQUE INDEX IF NOT EXISTS idx_play_events_source_rowid
    ON play_events(source, source_row_id)
    WHERE source_row_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_track_artists_artist
    ON track_artists(artist_id);

CREATE INDEX IF NOT EXISTS idx_tracks_normalized_title
    ON tracks(normalized_title);

-- Seed default sync_state
INSERT OR IGNORE INTO sync_state (key, value, updated_at)
VALUES ('last_synced_rowid', '0', strftime('%Y-%m-%dT%H:%M:%SZ', 'now'));
