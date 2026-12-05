-- 0006: Rekordbox mirror (read-only import) and export history (Phase 8)
-- The rb_* tables are a snapshot of the last import. They are replaced on every import and
-- nothing in them is ever written back to Rekordbox.

CREATE TABLE rb_imports (
    id            INTEGER PRIMARY KEY,
    source        TEXT NOT NULL,          -- master.db | xml
    source_path   TEXT NOT NULL,          -- the file you pointed at (never opened for writing)
    snapshot_path TEXT,                   -- the copy that was actually read (master.db only)
    imported_at   TEXT NOT NULL DEFAULT (datetime('now')),
    tracks        INTEGER,
    matched       INTEGER,
    playlists     INTEGER,
    cues          INTEGER,
    grids         INTEGER,
    notes_json    TEXT
);

CREATE TABLE rb_tracks (
    rb_id          TEXT PRIMARY KEY,
    track_id       INTEGER REFERENCES tracks(id) ON DELETE SET NULL,
    match          TEXT,                  -- path | name | NULL (not in this library)
    path           TEXT,
    title          TEXT,
    artist         TEXT,
    bpm            REAL,                  -- Rekordbox's value, shown as "rekordbox", never mixed into ours
    key            TEXT,                  -- Camelot, converted from Rekordbox's notation
    key_raw        TEXT,
    rating         INTEGER,               -- 0-5 stars
    color          TEXT,
    comment        TEXT,
    play_count     INTEGER,
    date_added     TEXT,
    length         REAL,
    grid_bpm       REAL,                  -- Rekordbox beat grid (first tempo)
    grid_variable  INTEGER,               -- 1 if the grid has more than one tempo
    grid_first     REAL,                  -- first beat (s)
    grid_downbeat  REAL,                  -- first beat numbered 1 (s)
    grid_offset_ms REAL,                  -- our grid minus Rekordbox's, median over the track
    grid_bar_match REAL                   -- share of our downbeats that are Rekordbox downbeats
);
CREATE INDEX idx_rb_tracks_track ON rb_tracks(track_id);

CREATE TABLE rb_cues (
    rb_id  TEXT NOT NULL,
    kind   TEXT NOT NULL,                 -- memory | hot | loop | hot_loop
    num    INTEGER,                       -- hot cue slot 0-7 (A-H); NULL for memory cues
    start  REAL NOT NULL,
    end    REAL,
    name   TEXT,
    color  TEXT
);
CREATE INDEX idx_rb_cues ON rb_cues(rb_id);

CREATE TABLE rb_playlists (
    rb_id     TEXT PRIMARY KEY,
    parent_id TEXT,
    name      TEXT NOT NULL,
    kind      TEXT NOT NULL,              -- folder | playlist | smart
    seq       INTEGER
);

CREATE TABLE rb_playlist_tracks (
    playlist_id TEXT NOT NULL,
    position    INTEGER NOT NULL,
    rb_id       TEXT NOT NULL,
    PRIMARY KEY (playlist_id, position)
);

CREATE TABLE exports (
    id         INTEGER PRIMARY KEY,
    kind       TEXT NOT NULL,             -- m3u8 | rekordbox_xml | usb
    source     TEXT NOT NULL,             -- set:<id> | crate:<id> | rb:<id>
    name       TEXT,
    path       TEXT NOT NULL,
    tracks     INTEGER,
    options_json TEXT,
    backup_path TEXT,                     -- the file we moved aside before overwriting, if any
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
