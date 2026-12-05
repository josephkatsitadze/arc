-- Phase 5: Set Architect. A set = a brief (what the set should be) + ordered slots (what you placed).
-- Nothing here is filled automatically: a slot only gets a track when you put one there.

CREATE TABLE sets (
    id          INTEGER PRIMARY KEY,
    name        TEXT NOT NULL,
    preset      TEXT,                       -- the preset it started from (informational)
    brief_json  TEXT NOT NULL,              -- duration, styles, BPM, energy, mood direction, stages, ...
    curves_json TEXT,                       -- your hand-drawn target curves; NULL = generated from the brief
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE set_slots (
    set_id   INTEGER NOT NULL REFERENCES sets(id) ON DELETE CASCADE,
    idx      INTEGER NOT NULL,              -- 0-based position in the set
    track_id INTEGER REFERENCES tracks(id) ON DELETE SET NULL,   -- NULL = empty position
    locked   INTEGER NOT NULL DEFAULT 0,
    note     TEXT,
    PRIMARY KEY (set_id, idx)
);
CREATE INDEX idx_set_slots_track ON set_slots(track_id);
