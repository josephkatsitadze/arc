-- 0002: audio analysis (Phase 3)

-- Raw measurements (djint.analysis.analyzer). One row per analysed track.
CREATE TABLE track_analysis (
    track_id            INTEGER PRIMARY KEY REFERENCES tracks(id) ON DELETE CASCADE,
    analysis_version    TEXT NOT NULL,
    analyzed_at         TEXT NOT NULL DEFAULT (datetime('now')),
    quick_hash          TEXT,
    seconds             REAL,
    duration            REAL,
    bpm                 REAL,
    bpm_raw             REAL,
    bpm_confidence      REAL,
    bpm_half            REAL,
    bpm_double          REAL,
    grid_jitter_ms      REAL,
    grid_shift_ms       REAL,
    grid_coverage       REAL,
    tempo_stable        INTEGER,
    tempo_drift         REAL,
    first_beat          REAL,
    downbeat_phase      INTEGER,
    downbeat_confidence REAL,
    key                 TEXT,   -- Camelot, e.g. 8A
    key_strength        REAL,
    key_confidence      REAL,
    key_alt             TEXT,
    key_agreement       TEXT,
    lufs                REAL,
    lra                 REAL,
    peak_db             REAL,
    centroid_hz         REAL,
    low_share           REAL,
    high_share          REAL,
    perc_ratio          REAL,
    onset_rate          REAL,
    kick_coverage       REAL,
    pulse_clarity       REAL,
    bass_fill           REAL,
    swing               REAL,
    swing_spread        REAL,
    offbeat             REAL,
    syncopation         REAL,
    n_bars              INTEGER
);

-- Sections with labels (computed by djint.dna from stored bar features).
CREATE TABLE track_segments (
    track_id  INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
    idx       INTEGER NOT NULL,
    start     REAL NOT NULL,
    end       REAL NOT NULL,
    start_bar INTEGER NOT NULL,
    bars      INTEGER NOT NULL,
    label     TEXT NOT NULL,
    energy    REAL,
    drive     REAL,
    kick      REAL,
    PRIMARY KEY (track_id, idx)
);

CREATE TABLE track_cues (
    track_id INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
    kind     TEXT NOT NULL,          -- mix_in | mix_out
    time     REAL NOT NULL,
    bar      INTEGER,
    note     TEXT
);
CREATE INDEX idx_cues_track ON track_cues(track_id);

-- Interpretation (djint.dna): library-calibrated scores. Re-computable in seconds.
CREATE TABLE track_dna (
    track_id        INTEGER PRIMARY KEY REFERENCES tracks(id) ON DELETE CASCADE,
    model_version   TEXT NOT NULL,
    computed_at     TEXT NOT NULL DEFAULT (datetime('now')),
    energy          REAL,   -- 1-10, main-section energy
    energy_avg      REAL,
    energy_peak     REAL,
    energy_intro    REAL,
    energy_outro    REAL,
    energy_range    REAL,   -- peak minus quietest section: how much the track moves
    drive           REAL,   -- 1-10
    groove_json     TEXT,   -- measured groove descriptors + derived labels
    texture_json    TEXT,
    components_json TEXT,   -- what each score was built from
    confidence_json TEXT
);

-- Your corrections. Never overwritten by analysis; later used to calibrate the models.
CREATE TABLE analysis_overrides (
    track_id   INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
    field      TEXT NOT NULL,         -- bpm | key | energy | drive
    value      TEXT,
    updated_at TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (track_id, field)
);

CREATE TABLE calibration (
    name       TEXT PRIMARY KEY,
    data       TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Everything the library table needs, with your overrides applied on top of analysis.
CREATE VIEW track_full AS
SELECT e.*,
  a.bpm AS a_bpm, a.bpm_confidence, a.key AS a_key, a.key_confidence, a.key_alt, a.lufs,
  d.energy AS a_energy, d.drive AS a_drive,
  COALESCE(CAST((SELECT value FROM analysis_overrides o WHERE o.track_id=e.id AND o.field='bpm') AS REAL), a.bpm) AS bpm,
  COALESCE((SELECT value FROM analysis_overrides o WHERE o.track_id=e.id AND o.field='key'), a.key) AS key,
  COALESCE(CAST((SELECT value FROM analysis_overrides o WHERE o.track_id=e.id AND o.field='energy') AS REAL), d.energy) AS energy,
  COALESCE(CAST((SELECT value FROM analysis_overrides o WHERE o.track_id=e.id AND o.field='drive') AS REAL), d.drive) AS drive,
  (SELECT COUNT(*) FROM analysis_overrides o WHERE o.track_id=e.id) AS analysis_override_count,
  CASE WHEN a.track_id IS NULL THEN 0 ELSE 1 END AS analysed
FROM track_effective e
LEFT JOIN track_analysis a ON a.track_id = e.id
LEFT JOIN track_dna d ON d.track_id = e.id;
