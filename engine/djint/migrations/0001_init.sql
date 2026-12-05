-- 0001: library foundation (Phase 2)

CREATE TABLE library_folders (
    id              INTEGER PRIMARY KEY,
    path            TEXT NOT NULL UNIQUE,
    added_at        TEXT NOT NULL DEFAULT (datetime('now')),
    last_scanned_at TEXT,
    enabled         INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE artwork (
    id        INTEGER PRIMARY KEY,
    sha1      TEXT NOT NULL UNIQUE,
    mime      TEXT,
    width     INTEGER,
    height    INTEGER,
    file_name TEXT NOT NULL
);

CREATE TABLE tracks (
    id            INTEGER PRIMARY KEY,
    folder_id     INTEGER REFERENCES library_folders(id) ON DELETE SET NULL,
    path          TEXT NOT NULL UNIQUE,
    rel_path      TEXT,
    file_size     INTEGER,
    file_mtime    REAL,
    quick_hash    TEXT,
    audio_md5     TEXT,
    format        TEXT,
    codec         TEXT,
    sample_rate   INTEGER,
    bit_depth     INTEGER,
    bitrate       INTEGER,
    channels      INTEGER,
    duration      REAL,
    title         TEXT,
    artist        TEXT,
    album         TEXT,
    album_artist  TEXT,
    genre         TEXT,
    year          TEXT,
    label         TEXT,
    comment       TEXT,
    track_number  TEXT,
    isrc          TEXT,
    tag_bpm       REAL,   -- written by other software (Rekordbox, Beatport...). NOT our analysis.
    tag_key       TEXT,   -- idem
    artwork_id    INTEGER REFERENCES artwork(id) ON DELETE SET NULL,
    date_added    TEXT NOT NULL DEFAULT (datetime('now')),
    date_modified TEXT,
    last_seen_at  TEXT,
    missing       INTEGER NOT NULL DEFAULT 0,
    scan_error    TEXT
);
CREATE INDEX idx_tracks_quick_hash ON tracks(quick_hash);
CREATE INDEX idx_tracks_audio_md5 ON tracks(audio_md5);
CREATE INDEX idx_tracks_folder ON tracks(folder_id);

CREATE TABLE metadata_overrides (
    track_id   INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
    field      TEXT NOT NULL,
    value      TEXT,
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (track_id, field)
);

CREATE TABLE tags (
    id    INTEGER PRIMARY KEY,
    name  TEXT NOT NULL UNIQUE COLLATE NOCASE,
    kind  TEXT NOT NULL DEFAULT 'custom',
    color TEXT
);

CREATE TABLE track_tags (
    track_id   INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
    tag_id     INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
    source     TEXT NOT NULL DEFAULT 'user',
    confidence REAL,
    PRIMARY KEY (track_id, tag_id)
);

CREATE TABLE analysis_status (
    track_id       INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
    stage          TEXT NOT NULL,
    status         TEXT NOT NULL,
    engine_version TEXT,
    started_at     TEXT,
    finished_at    TEXT,
    error          TEXT,
    PRIMARY KEY (track_id, stage)
);

CREATE TABLE scan_runs (
    id              INTEGER PRIMARY KEY,
    started_at      TEXT NOT NULL DEFAULT (datetime('now')),
    finished_at     TEXT,
    status          TEXT NOT NULL DEFAULT 'running',
    folders         TEXT,
    files_seen      INTEGER DEFAULT 0,
    files_new       INTEGER DEFAULT 0,
    files_updated   INTEGER DEFAULT 0,
    files_unchanged INTEGER DEFAULT 0,
    files_missing   INTEGER DEFAULT 0,
    files_moved     INTEGER DEFAULT 0,
    errors          INTEGER DEFAULT 0
);

CREATE TABLE scan_errors (
    scan_id INTEGER REFERENCES scan_runs(id) ON DELETE CASCADE,
    path    TEXT,
    error   TEXT,
    at      TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Tags with user overrides applied. The UI reads from this view.
CREATE VIEW track_effective AS
SELECT t.*,
  COALESCE((SELECT value FROM metadata_overrides o WHERE o.track_id=t.id AND o.field='title'),  t.title)  AS e_title,
  COALESCE((SELECT value FROM metadata_overrides o WHERE o.track_id=t.id AND o.field='artist'), t.artist) AS e_artist,
  COALESCE((SELECT value FROM metadata_overrides o WHERE o.track_id=t.id AND o.field='album'),  t.album)  AS e_album,
  COALESCE((SELECT value FROM metadata_overrides o WHERE o.track_id=t.id AND o.field='genre'),  t.genre)  AS e_genre,
  COALESCE((SELECT value FROM metadata_overrides o WHERE o.track_id=t.id AND o.field='label'),  t.label)  AS e_label,
  COALESCE((SELECT value FROM metadata_overrides o WHERE o.track_id=t.id AND o.field='year'),   t.year)   AS e_year,
  COALESCE((SELECT value FROM metadata_overrides o WHERE o.track_id=t.id AND o.field='comment'),t.comment) AS e_comment,
  (SELECT COUNT(*) FROM metadata_overrides o WHERE o.track_id=t.id) AS override_count
FROM tracks t;
