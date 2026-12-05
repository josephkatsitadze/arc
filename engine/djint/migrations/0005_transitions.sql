-- Phase 6: Transition Lab. Your choices for a pair of tracks (A into B): mix points, overlap
-- length, which flagged problems you accept as intentional, and your own rating and note.
-- Scores are not stored: they are recomputed from the analysis every time.

CREATE TABLE transitions (
    a_id          INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
    b_id          INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
    out_bar       INTEGER,            -- bar of A where the overlap starts (NULL = suggested)
    in_bar        INTEGER,            -- bar of B that lands on it (NULL = suggested)
    bars          INTEGER,            -- overlap length in bars (NULL = suggested)
    accepted_json TEXT,               -- flag ids you marked as intentional, e.g. ["harmonic_clash"]
    settings_json TEXT,               -- last preview settings (approach, gain, swap bar, ...)
    rating        INTEGER,            -- your verdict 1-5, NULL = none
    note          TEXT,
    updated_at    TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (a_id, b_id)
);
