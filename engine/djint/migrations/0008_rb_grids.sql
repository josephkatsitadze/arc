-- 0008: Rekordbox's own beat grid per imported track (every beat), so hot cues snap to exactly
-- the beats the players quantise to, including tracks whose grid has tempo changes.
CREATE TABLE rb_grids (
    rb_id  TEXT PRIMARY KEY,
    times  BLOB NOT NULL,     -- float64 seconds, little-endian
    beats  BLOB NOT NULL      -- uint8 beat-in-bar (1 = downbeat)
);
