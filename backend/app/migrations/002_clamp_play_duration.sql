-- Clamp inflated Playback Reporting PlayDuration values caused by paused/suspended client sessions

UPDATE play_events
SET play_duration_sec = (
    SELECT t.duration_sec
    FROM tracks t
    WHERE t.id = play_events.track_id
)
WHERE EXISTS (
    SELECT 1
    FROM tracks t
    WHERE t.id = play_events.track_id
      AND t.duration_sec IS NOT NULL
      AND t.duration_sec > 0
      AND play_events.play_duration_sec > t.duration_sec
);

UPDATE play_events
SET play_duration_sec = 1800
WHERE play_duration_sec > 1800
  AND EXISTS (
      SELECT 1
      FROM tracks t
      WHERE t.id = play_events.track_id
        AND (t.duration_sec IS NULL OR t.duration_sec <= 0)
  );
