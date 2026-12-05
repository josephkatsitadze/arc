-- 0007: your hot cues (pads A-H), edited in Track DNA and exported to Rekordbox XML.
CREATE TABLE hot_cues (
    track_id   INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
    num        INTEGER NOT NULL CHECK (num BETWEEN 0 AND 7),   -- 0 = A ... 7 = H
    start      REAL NOT NULL,                                  -- seconds from the start of the file
    name       TEXT,
    color      TEXT,                                           -- #rrggbb
    grid       TEXT,                                           -- grid it was snapped to: rekordbox | ours | off
    updated_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    PRIMARY KEY (track_id, num)
);
