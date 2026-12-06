"""Isolated Playback Reporting SQL query for easy inspection against live Jellyfin."""

# Verify exact column casing against your Jellyfin Playback Reporting plugin's
# PlaybackActivity table schema if customizing.
PLAYBACK_REPORTING_BATCH_QUERY_TEMPLATE = """
SELECT
    ROWID AS row_id,
    DateCreated,
    UserId,
    ItemId,
    ItemName,
    PlayDuration,
    ClientName,
    DeviceName
FROM PlaybackActivity
WHERE ItemType = 'Audio'
  AND ROWID > {last_rowid}
ORDER BY ROWID ASC
LIMIT {batch_size}
""".strip()


def build_playback_reporting_query(last_rowid: int, batch_size: int) -> str:
    """Build the parameterized Playback Reporting batch query."""
    return PLAYBACK_REPORTING_BATCH_QUERY_TEMPLATE.format(
        last_rowid=int(last_rowid),
        batch_size=int(batch_size),
    )
