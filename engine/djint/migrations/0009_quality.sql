-- 0009: is a lossless file really lossless? (djint.analysis.quality: a heuristic, never proof)
CREATE TABLE track_quality (
    track_id        INTEGER PRIMARY KEY REFERENCES tracks(id) ON DELETE CASCADE,
    quality_version TEXT NOT NULL,
    quick_hash      TEXT,
    analyzed_at     TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    verdict         TEXT NOT NULL,   -- genuine | lossy_source | suspect | upsampled | padded | inconclusive | lossy
    confidence      TEXT NOT NULL,   -- high | medium | low
    flags           TEXT,            -- comma list: upsampled, padded_bits, reencoded
    note            TEXT,
    cutoff_hz       REAL,            -- steepest drop above 10 kHz
    cliff_db        REAL,            -- size of that drop
    above_db        REAL,            -- level above the drop, relative to the midrange
    hf_db           REAL,            -- 12-15 kHz level relative to the midrange
    content_top_hz  REAL,            -- highest frequency within 60 dB of the midrange
    sample_rate     INTEGER,
    bits_used       INTEGER,
    seconds         REAL
);

-- files moved to the Trash from the duplicates review (the track row is kept, marked missing)
CREATE TABLE trash_log (
    id          INTEGER PRIMARY KEY,
    track_id    INTEGER,
    path        TEXT NOT NULL,
    kept_id     INTEGER,
    size        INTEGER,
    reason      TEXT,
    trashed_at  TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
);

-- track_full gains the quality verdict (same definition as 0002 otherwise)
DROP VIEW track_full;
CREATE VIEW track_full AS
SELECT e.*,
  a.bpm AS a_bpm, a.bpm_confidence, a.key AS a_key, a.key_confidence, a.key_alt, a.lufs,
  d.energy AS a_energy, d.drive AS a_drive,
  COALESCE(CAST((SELECT value FROM analysis_overrides o WHERE o.track_id=e.id AND o.field='bpm') AS REAL), a.bpm) AS bpm,
  COALESCE((SELECT value FROM analysis_overrides o WHERE o.track_id=e.id AND o.field='key'), a.key) AS key,
  COALESCE(CAST((SELECT value FROM analysis_overrides o WHERE o.track_id=e.id AND o.field='energy') AS REAL), d.energy) AS energy,
  COALESCE(CAST((SELECT value FROM analysis_overrides o WHERE o.track_id=e.id AND o.field='drive') AS REAL), d.drive) AS drive,
  (SELECT COUNT(*) FROM analysis_overrides o WHERE o.track_id=e.id) AS analysis_override_count,
  CASE WHEN a.track_id IS NULL THEN 0 ELSE 1 END AS analysed,
  q.verdict AS quality, q.confidence AS quality_confidence
FROM track_effective e
LEFT JOIN track_analysis a ON a.track_id = e.id
LEFT JOIN track_dna d ON d.track_id = e.id
LEFT JOIN track_quality q ON q.track_id = e.id;
