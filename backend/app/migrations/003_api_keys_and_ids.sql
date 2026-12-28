-- Add explicit Jellyfin album/artist IDs, scoped API keys, and metadata-only audit log

ALTER TABLE artists ADD COLUMN jellyfin_artist_id TEXT;
ALTER TABLE tracks ADD COLUMN jellyfin_album_id TEXT;

-- Safe partial backfill of tracks.jellyfin_album_id from art_cache_key.
-- Only copies when art_cache_key is an item_* key distinct from the track's own jellyfin_item_id.
-- artists.jellyfin_artist_id is intentionally NOT backfilled from artists.art_cache_key because
-- legacy pre-fix rows could hold album IDs; sync_worker and the on-demand resolver fill it safely.
UPDATE tracks
SET jellyfin_album_id = substr(art_cache_key, 6)
WHERE jellyfin_album_id IS NULL
  AND art_cache_key LIKE 'item_%'
  AND substr(art_cache_key, 6) != ''
  AND substr(art_cache_key, 6) != COALESCE(jellyfin_item_id, '');

CREATE TABLE IF NOT EXISTS api_keys (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_user_id TEXT NOT NULL,
    name TEXT NOT NULL,
    key_prefix TEXT NOT NULL,
    key_hash TEXT NOT NULL UNIQUE,
    scopes_json TEXT NOT NULL DEFAULT '["stats:read"]',
    allowed_user_ids_json TEXT NOT NULL,
    expires_at TEXT,
    revoked_at TEXT,
    last_used_at TEXT,
    created_at TEXT NOT NULL,
    FOREIGN KEY (owner_user_id) REFERENCES users(jellyfin_user_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS api_audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    key_id INTEGER NOT NULL,
    target_user_id TEXT,
    transport TEXT NOT NULL,
    action TEXT NOT NULL,
    status_code INTEGER NOT NULL,
    duration_ms INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY (key_id) REFERENCES api_keys(id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_api_keys_owner
    ON api_keys(owner_user_id);

CREATE INDEX IF NOT EXISTS idx_api_keys_hash
    ON api_keys(key_hash);

CREATE INDEX IF NOT EXISTS idx_api_audit_log_key_time
    ON api_audit_log(key_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_artists_jf_id
    ON artists(jellyfin_artist_id);

CREATE INDEX IF NOT EXISTS idx_tracks_jf_album_id
    ON tracks(jellyfin_album_id);
