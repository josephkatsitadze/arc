-- Phase 4: model estimates, mood/vocal/style interpretation, ratings, crates.

-- Raw model outputs (Essentia / MTG pretrained networks). Estimates, not measurements.
CREATE TABLE track_ml (
    track_id         INTEGER PRIMARY KEY REFERENCES tracks(id) ON DELETE CASCADE,
    ml_version       TEXT NOT NULL,
    quick_hash       TEXT,
    analysed_at      TEXT NOT NULL DEFAULT (datetime('now')),
    seconds          REAL,
    patches          INTEGER,
    voice_mean       REAL,   -- mean P(voice) over ~1 s patches
    voice_fraction   REAL,   -- share of patches with P(voice) > 0.5
    voice_longest_s  REAL,   -- longest continuous vocal stretch
    voice_female     REAL,   -- P(female) over vocal patches; NULL when too little voice
    aggressive REAL, sad REAL, happy REAL, relaxed REAL, party REAL,
    dark_timbre REAL, dark_nsynth REAL, tonal REAL,
    danceability REAL, approachability REAL, engagement REAL,
    valence REAL, arousal REAL,     -- DEAM, 1-9
    moodtheme_json   TEXT,          -- MTG-Jamendo 56 mood/theme probabilities
    styles_json      TEXT           -- top Discogs-400 styles [[name, p], ...]
);

-- Interpretation of the above + Phase 3 measurements (re-computable, see dna.py)
ALTER TABLE track_dna ADD COLUMN mood_json  TEXT;  -- 13 axes: {axis: {value, confidence, basis}}
ALTER TABLE track_dna ADD COLUMN vocal_json TEXT;  -- {class, fraction, longest_s, basis}
ALTER TABLE track_dna ADD COLUMN style_json TEXT;  -- {primary, secondary[], basis}
ALTER TABLE track_dna ADD COLUMN vocal_class TEXT;
ALTER TABLE track_dna ADD COLUMN style_primary TEXT;

-- Things only you know: rating, and what you have opened in the app (for "overlooked")
CREATE TABLE track_user (
    track_id        INTEGER PRIMARY KEY REFERENCES tracks(id) ON DELETE CASCADE,
    rating          INTEGER CHECK (rating BETWEEN 0 AND 5),
    opened_count    INTEGER NOT NULL DEFAULT 0,
    last_opened_at  TEXT,
    updated_at      TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Crates: manual (a list of tracks) or smart (a saved Explorer query)
CREATE TABLE crates (
    id          INTEGER PRIMARY KEY,
    name        TEXT NOT NULL,
    kind        TEXT NOT NULL CHECK (kind IN ('manual', 'smart')),
    query_json  TEXT,
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at  TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE crate_tracks (
    crate_id  INTEGER NOT NULL REFERENCES crates(id) ON DELETE CASCADE,
    track_id  INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
    position  INTEGER NOT NULL DEFAULT 0,
    added_at  TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (crate_id, track_id)
);
CREATE INDEX idx_track_tags_tag ON track_tags(tag_id);
