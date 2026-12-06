# ARC — Architecture

Status: Phase 1 (architecture) done · Phase 2 (desktop foundation) built · Phases 3–8 planned.

This document is the plan the code follows. When a decision here changes, change this file in the same commit.

---

## 1. Reading the brief

The brief asks for three things that need different kinds of engineering:

| Layer | Question it answers | Nature | Where it lives |
|---|---|---|---|
| **Measurement** | What is in the audio? (BPM, beats, key, loudness, spectrum, sections) | Signal processing: deterministic, testable against ground truth | `engine/djint/analysis/` (Phase 3) |
| **Interpretation** | What does it feel like? (energy, drive, darkness, groove, texture) | Models built on top of measurements, so they are opinions with a confidence attached | `engine/djint/dna/` (Phase 3–4) |
| **Composition** | What does it do in a set? (next-track candidates, transitions, narrative, critique) | Scoring and explanation that read only from the first two layers | `engine/djint/sets/` (Phase 5–7) |

These three layers are separate modules with one-way dependencies (measurement → interpretation → composition). That is what lets us:

* re-run interpretation without decoding audio again (it reads cached features),
* replace a model (for example a hand-tuned drive heuristic with a learned one) without touching set logic,
* show where every number came from: each value records its source and confidence.

**The hard truth:** there is no open-source model that outputs "darkness 7/10" or "drive 8/10" for underground house and techno. Those scores have to be **built** from measurable features plus pretrained embeddings, then **calibrated against your own judgement**. The app therefore treats your manual corrections as training data (Phase 4+), not just overrides.

---

## 2. Technology evaluation (verified on this machine, M2 Max, macOS 27, arm64)

Each library was test-installed into a Python 3.12 environment on this Mac before being chosen.

| Library | Licence | arm64 wheel | Use | Decision |
|---|---|---|---|---|
| **Essentia 2.1b6** | **AGPL-3.0** | ✅ installs & imports | BPM (`RhythmExtractor2013`), key (`KeyExtractor`, edma/bgate profiles tuned for EDM), EBU R128 loudness, spectral features, TF models (genre/mood/danceability embeddings via Essentia-TensorFlow) | **Primary MIR engine**: the best key and tempo quality for electronic music |
| **librosa 1.0** | ISC | ✅ | onset envelopes, tempograms, self-similarity for structure, HPSS (percussive vs harmonic) | **Secondary**: structure segmentation, drive and groove features |
| **mutagen 1.48** | GPL-2.0+ | pure Python | tag reading (FLAC/MP3/AIFF/WAV/M4A), embedded artwork | **Phase 2 metadata** |
| **soundfile / libsndfile** | BSD / LGPL | ✅ | fast FLAC/WAV/AIFF decode | Phase 3 decode |
| **FFmpeg** (Homebrew) | LGPL/GPL build | ✅ installed | decode fallback (MP3/M4A/odd FLAC), transition preview rendering | Called as a subprocess, never linked |
| **Chromaprint (`fpcalc`)** | LGPL-2.1 | via Homebrew | acoustic fingerprint for near-duplicate recordings | **Not used** (Phase 4): the discogs-effnet embedding already identifies the same recording (cosine ≥ 0.985 plus same tempo and key), with no extra dependency |
| **essentia-tensorflow 2.1b6** | AGPL-3.0 | ✅ | runs the MTG models on CPU | Phase 3b/4 |
| **MTG pretrained models** | **CC BY-NC-SA 4.0** | n/a | discogs-effnet embedding + heads; msd-musicnn → DEAM valence/arousal | Downloaded once on request, SHA-256 pinned |
| aubio | GPL-3.0 | build from source | onset/tempo | **Not chosen**: Essentia and librosa already cover it |
| madmom | BSD code, **models CC BY-NC-SA** | fragile on Py ≥3.10 | excellent downbeat tracking | **Optional, later**: its models are non-commercial, so it stays an opt-in plugin |
| pyrekordbox | MIT | pure Python | read Rekordbox 6/7 `master.db` (SQLCipher) and `rekordbox.xml` | Phase 8, **read-only** |

### Licensing consequences (important)

* **Essentia is AGPL-3.0.** For a personal tool you run on your own Mac, this has no practical effect. If the app is ever **distributed** (given away or sold), the whole app must be released under an AGPL-compatible licence, or Essentia must be replaced with the permissive stack (librosa + a permissive key detector). Because measurement is a separate module behind a stable interface (`analysis/backends/`), Essentia can be swapped out.
* mutagen (GPL-2.0+) has the same distribution caveat. The permissive alternative is `tinytag` (MIT).
* The Essentia pretrained models (MTG) are mostly **CC BY-NC-SA 4.0**: fine for personal use, not for commercial use.
* FFmpeg runs as a separate process, so its licence does not propagate.

### Application stack

| Concern | Choice | Why |
|---|---|---|
| Desktop shell | **Tauri 2** (Rust) | Native macOS window via WKWebView, ~10 MB footprint, native folder dialogs, no bundled Chromium. Electron rejected (300 MB+, memory hungry next to Rekordbox). |
| UI | **React 19 + TypeScript + Vite** | Mature, strongly typed, fast HMR |
| Analysis engine | **Python 3.12 service** (FastAPI on `127.0.0.1:47815`), started and stopped by the Tauri shell | All of the MIR ecosystem is Python. 3.12 because Essentia wheels target it (3.13/3.14 support lags). |
| Storage | **SQLite** (WAL mode) | Single file, zero admin, handles 100k+ tracks. Feature arrays (waveforms, energy curves) are stored as compressed blobs or `.npz` files in the cache directory. |
| Concurrency | Scan: thread pool (I/O bound). Analysis: **process pool**, `cpu_count − 2` workers (M2 Max: 10 workers), each decoding and analysing one track | Avoids the GIL for DSP; keeps the UI and Rekordbox responsive |

Why Python runs as a local HTTP service instead of embedded in Rust: it keeps the MIR code testable from the command line (`python -m djint scan …`), lets the UI run in a normal browser during development, and survives an engine crash without taking the window down.

**Nothing leaves the computer.** The engine binds to 127.0.0.1 only. No part of the app calls an external AI service.

---

## 3. File locations

| What | Where |
|---|---|
| Database | `~/Library/Application Support/ARC DJ/library.db` |
| Artwork cache | `~/Library/Application Support/ARC DJ/artwork/` (deduplicated by content hash) |
| Feature cache (Phase 3) | `~/Library/Application Support/ARC DJ/features/<track-id>.npz` |
| DB backups | `~/Library/Application Support/ARC DJ/backups/` (taken before every migration and on demand; last 20 kept) |
| Logs | `~/Library/Logs/ARC DJ/engine.log` (rotating) |

Override with `DJINT_HOME=/some/path` for testing.

**Music files are opened read-only. The engine never writes to a music file.** The only file operation is removing a duplicate the user selected and confirmed: the file is moved to the macOS Trash with NSFileManager `trashItemAtURL` (never deleted), logged in `trash_log` with its place in the Trash, and can be restored from the app. Manual corrections are stored in the database as overrides on top of the file's tags. Writing tags back to files (if ever wanted) will be a separate, explicit, per-file action with a backup.

---

## 4. Database schema

Migrations are numbered SQL files applied in order (`engine/djint/migrations/NNNN_*.sql`). The DB is backed up before any pending migration runs.

### Implemented in migration 0001 (Phase 2)

```
library_folders   id, path UNIQUE, added_at, last_scanned_at, enabled
tracks            id, folder_id → library_folders, path UNIQUE, rel_path,
                  file_size, file_mtime, quick_hash, audio_md5,
                  format, codec, sample_rate, bit_depth, bitrate, channels, duration,
                  title, artist, album, album_artist, genre, year, label, comment,
                  track_number, isrc,
                  tag_bpm, tag_key            ← values written by other software; NOT analysis
                  artwork_id → artwork,
                  date_added, date_modified, last_seen_at, missing (0/1),
                  scan_error
metadata_overrides track_id, field, value, updated_at   PK(track_id, field)
artwork           id, sha1 UNIQUE, mime, width, height, file_name
tags              id, name UNIQUE, kind ('custom'|'vibe'|'genre'|…), color
track_tags        track_id, tag_id, source ('user'|'analysis'), confidence
analysis_status   track_id, stage, status ('pending'|'running'|'done'|'error'),
                  engine_version, started_at, finished_at, error   PK(track_id, stage)
scan_runs         id, started_at, finished_at, status, folders, files_seen,
                  files_new, files_updated, files_unchanged, files_missing,
                  files_moved, errors
scan_errors       scan_id, path, error, at
duplicate_groups  (view) audio_md5 / quick_hash groups with count > 1
track_effective   (view) tags with overrides applied
```

Identity rules:

* `path` is the primary key from the user's point of view.
* `quick_hash` = SHA-1 of (size, first 256 KB, last 256 KB). It detects **moved or renamed** files: if a path disappears and a new path has the same quick_hash, the row (and later all its analysis) moves with it instead of being re-analysed.
* `audio_md5` = the MD5 of the decoded audio that FLAC stores in its STREAMINFO block. Two FLACs with identical audio but different tags or filenames are an **exact duplicate recording**. Near-duplicates (same recording, different encode or format) need acoustic fingerprints (Phase 4).
* Change detection = `(file_size, file_mtime)`. Unchanged files are skipped, so a rescan of 1,000 unchanged tracks takes about a second, and an interrupted scan simply resumes.

### Implemented in migrations 0002 (Phase 3), 0003 (Phase 4), 0004 (Phase 5), 0005 (Phase 6) and 0006 (Phase 8)

```
track_analysis     measured DSP values: bpm (+ alternatives, confidence), beat grid, grid_shift_ms,
                   key (+ 2nd profile, strength), loudness, band shares, groove measurements
                   (swing, syncopation, offbeat, kick_coverage, pulse clarity…)
track_segments     sections with energy/drive, phrase-aligned
track_cues         mix-in / mix-out candidates
track_dna          energy, drive, groove/texture labels, mood_json (13 axes, each
                   {value, confidence, inputs}), vocal_json, style_json, vocal_class, style_primary
track_ml           raw model outputs: voice curve stats, mood heads, DEAM valence/arousal,
                   moodtheme tags, Discogs styles (top 8)
analysis_overrides your corrections: bpm, key, energy, drive, mood:<axis>, vocal, style; they always win
calibration        library-wide cached data (percentile tables)
track_user         rating 0–5, opened_count, last_opened_at
crates             manual or smart (query_json); crate_tracks
sets               name, preset, brief_json (the whole brief incl. stages), curves_json
                   (your drawn target curves; NULL = generated from the brief)
set_slots          set_id, idx, track_id NULL (empty position), locked, note
transitions        a_id, b_id (PK): your mix points (out_bar, in_bar, bars; NULL = suggested), flags you accepted as
                   intentional, last preview settings, rating, note. Scores are recomputed, never stored.
rb_imports         one row per Rekordbox import: source (master.db | xml), the file read, counts, notes
rb_tracks          mirror of the last import: Rekordbox id, matched track_id (path | name), Rekordbox BPM/key/
                   rating/colour/comment/play count, grid (bpm, first beat, downbeat, variable), and the
                   comparison with ours (grid_offset_ms, grid_bar_match)
rb_cues            memory / hot cues and loops; rb_playlists (tree) and rb_playlist_tracks
rb_grids           rb_id: Rekordbox's beat grid, every beat (float64 times, uint8 beat-in-bar), for snapping
track_quality      track_id: lossless-check verdict (genuine | lossy_source | suspect | upsampled | padded |
                   inconclusive | lossy), confidence, note and the measurements (cut-off, cliff, content top, bits used)
trash_log          duplicates moved to the Trash: original path, path in the Trash, kept copy, restored_at
hot_cues           track_id, num 0-7 (A-H) PK: start, name, colour #rrggbb, grid it was snapped to
                   (rekordbox | ours | off); deleted with the track
exports            every file written: kind (m3u8 | rekordbox_xml | usb), source, path, options, the file
                   moved aside if one existed
```

Large arrays (waveform, curves, voice curve, embeddings) live in `features/<id>.npz` and `<id>.ml.npz`, not in SQLite.

### Still designed for later phases (not created yet)

```
track_analysis   track_id PK, engine_version, analyzed_at,
                 bpm, bpm_confidence, bpm_half, bpm_double, bpm_stable (bool),
                 beat_grid_offset, beats_blob, downbeats_blob,
                 key, key_scale, key_camelot, key_confidence, key_alt,
                 lufs_integrated, lufs_range, true_peak_db, dynamic_range,
                 spectral_centroid_mean, sub_bass_ratio, low_ratio, mid_ratio, high_ratio,
                 onset_density, percussive_ratio, waveform_blob (3-band, 150 px/s)
track_segments   track_id, idx, start, end, label (intro|groove|breakdown|build|drop|main|outro),
                 energy, confidence, is_mix_in, is_mix_out, phrase_bars
track_curves     track_id, kind (energy|drive|tension|brightness), resolution_s, blob
track_dna        track_id PK, model_version,
                 energy, drive, darkness, brightness, melancholy, euphoria, tension, warmth,
                 aggression, mystery, depth, hypnotic, sensuality, playfulness, cinematic,
                 groove_json, texture_json, vocal_class, vocal_intensity,
                 genre_primary, genre_secondary_json, embedding_blob (for similarity),
                 confidence_json
dna_overrides    track_id, field, value, updated_at       ← your corrections = calibration data
```

---

## 5. Analysis pipeline (Phase 3+)

```
file ──decode (soundfile / ffmpeg) → 44.1 kHz mono float32 (+ stereo kept for loudness)
  │
  ├─ Stage A  technical   (Essentia)
  │     RhythmExtractor2013(multifeature) → BPM, beats, confidence
  │       └ BPM sanity: fold into 100–150 window for house/techno, report half/double alternatives,
  │         measure tempo stability across 30-s windows; flag variable tempo
  │     KeyExtractor(profile='edma') + ('bgate') → key, scale, strength; disagreement → low confidence
  │     LoudnessEBUR128 → integrated LUFS, LRA; TruePeakDetector
  │     3-band waveform (≤200 Hz / 200–2k / >2k), 150 points/s
  │
  ├─ Stage B  features    (librosa + Essentia, frame-level, cached .npz)
  │     onset strength, HPSS percussive ratio, kick-band (40–120 Hz) envelope & regularity,
  │     sub/low/mid/high energy per bar, spectral centroid/flatness, novelty curve,
  │     beat-synchronous chroma (harmonic change detection)
  │
  ├─ Stage C  structure
  │     bar-synchronous self-similarity + novelty → section boundaries snapped to 8/16/32-bar phrases
  │     sections labelled by energy relative to the track (intro/outro = edges with reduced
  │     kick/low band; breakdown = kick absent ≥ 8 bars; build = rising high-band + density; drop = return)
  │     mix-in/out candidates = phrase-aligned regions with stable kick and low harmonic density
  │
  ├─ Stage D  DNA interpretation   (separate module; each score stores the inputs it used)
  │     energy timeline  = f(loudness, onset density, high-band energy, spectral flux) per bar
  │     drive            = f(kick regularity, low-band movement, percussive persistence, low variance of groove)
  │     groove descriptors from inter-onset histograms and swing ratio on 16ths
  │     mood/texture     = Essentia-TF embeddings (discogs-effnet, MSD-musicnn) + mood heads
  │                        → mapped to the 13 axes, **with confidence**, then calibrated per user
  │     vocals           = Essentia voice/instrumental classifier per segment
  │                        → instrumental / samples / spoken / full vocal
  │
  └─ Stage E  index        similarity vector = normalised DNA + embedding; nearest-neighbour index
```

Each stage writes `analysis_status(track_id, stage)`, so analysis is **resumable and incremental**. Bumping a stage's `engine_version` re-runs only that stage.

**Rules that are enforced in code, not just in this document:**

* No random or placeholder values. A missing value is `NULL` and the UI shows "not analysed".
* Every analysed value has a confidence. Below a threshold, the UI shows the value as uncertain (dimmed, with `?`) and lists the alternatives (for example "126 · alt 63 / 252").
* Tag BPM and tag key (from Rekordbox or Beatport) are displayed **separately** from detected values and are never mixed into them. Disagreement between them is itself a useful flag.

### Expected accuracy (honest)

| Feature | Realistic expectation on 4/4 house & techno |
|---|---|
| BPM | ±0.1 BPM, >95 % correct. Errors cluster at half/double time and on beatless intros. |
| Key | ~70–80 % exact, ~85–90 % "within fifths/relative". Hypnotic techno with no tonal centre gets low confidence, which is the correct answer for those tracks. |
| Downbeats / phrase | Good on 4/4 with a clear kick; weaker on long ambient intros |
| Section boundaries | ±1 bar in most cases; the labels are heuristic |
| Energy / drive | Derived; meaningful *relatively* inside your library and improved by your corrections |
| Mood axes (darkness etc.) | The weakest layer. Pretrained mood models were trained on pop/rock tagging; expect them to need calibration from your edits. |

### As built (Phases 3, 3b and 4)

**Grid alignment.**
- The kick envelope is the low-passed signal (below 110 Hz) in true 1 ms bins.
- A kick counts when there is a dip and then a rise of more than 7 dB within −15…+90 ms of a beat, since the sub body of a kick arrives late.
- The grid is shifted by ½ or ±¼ beat only when:
  - kick coverage improves by at least 0.25 and at least 1.5×; and
  - an independent median-rise check agrees.
- This fixed every real mis-shift found in validation without moving correct grids.

**Model stage.** It decodes at 16 kHz in 16 s chunks and runs, on about 1 s patches:
- the discogs-effnet embedding (1280-d), and from it the genre-400, voice/instrumental, gender, moodtheme (56 tags), five mood, bright/dark, timbre, danceability, approachability and engagement heads;
- msd-musicnn into DEAM, for valence and arousal.

Two heads were dropped after testing:
- `nsynth_acoustic_electronic` gave outputs identical to `timbre`;
- `tonal_atonal` did not separate tracks in this library, so measured key strength is used instead.

**Mood axes.** Each of the 13 axes is a weighted mean of its inputs, each input converted to a percentile within your library. The composite is re-ranked to 1–10.
- Inputs mix model outputs and measurements; for example, darkness = dark timbre, NSynth dark, the dark moodtheme tag and inverse valence.
- Confidence = 0.75 × (0.35 + 0.65 × agreement between the inputs). It is capped at 0.75 because these are model interpretations.
- Every axis stores its inputs, which Track DNA shows.

**Vocals.** The voice curve is median-smoothed over 5 patches, then classified:
- instrumental: under 6 % voiced, no run of 8 s or more;
- full vocals: at least 30 % voiced, with a run of 16 s or more;
- otherwise vocal samples.

**Similarity (Explorer).**
- Six aspects are each converted to a rank against the whole library, then weighted: sound (cosine of standardised embeddings), mood, groove, energy, harmony (Camelot relation) and tempo (with half/double).
- Default weights: sound .40, mood .20, groove .20, energy .10, harmony .05, tempo .05.
- The explanation quotes the strongest aspects and the axes both tracks share.

**Library map (removed, December 2026).** A UMAP projection of the library, first 2-D and then tried in 3-D, was removed: it looked interesting but didn't help pick tracks. Find (with similarity) and Overlooked cover that job. umap-learn left the dependencies with it.

**Index.** The Explorer keeps an in-memory index rebuilt when a cheap DB signature changes (counts and latest timestamps of the analysis, model, DNA, override, tag, crate and user tables).

**Performance on the M2 Max, 10 workers:**
- DSP stage: 945 s for 1,045 tracks.
- Model stage: about 3.6 s per track alone, ~12.6 s per track per worker under full load.
- A full first analysis of both stages takes about an hour.
- With TensorFlow limited to one thread per worker it was slower, so the default thread pool is kept.

---

### As built (Phase 5)

* **Target curves.** A floor drifts from the brief's start to end energy; each stage (intro, development, build, peak, release, plateau, resolution) places its start and end between that floor and the peak. Peak levels are normalised so the highest peak reaches the brief's peak intensity; the breakdowns setting deepens releases. Drive follows one of four profiles; BPM is linear from start to end. A curve you draw replaces the generated one until you reset it.
* **Recommendations** score each candidate for a position on character, energy, drive, emotion, groove, BPM, harmony, texture, structure and narrative (weights in `architect.WEIGHTS`), averaged over the criteria that can be judged. Avoided atmospheres cost 15 %. Copies of placed tracks are excluded by name and by embedding similarity. Each candidate carries reasons and problems in plain language; six "other directions" offer alternatives (more energy, gentler, darker, brighter, deeper, a change of sound). Nothing is placed automatically.
* **Analysis** finds peaks and valleys by prominence and reports early peaks, long high plateaus the brief did not ask for, missing contrast, too many dips or long breakdowns, valleys that build anticipation (or lead nowhere), a repetitive second half (embedding coherence), a disconnected or abrupt ending, and abrupt energy/tempo/key steps, plus a verdict per narrative stage. An unfinished set is judged so far: the ending only once the last position is filled.

### As built (Phase 6)

* **Plan.** A transition is judged for concrete mix points: A's bar where the overlap starts, B's bar landing on it, and the overlap length. Sections start on a 4-bar grid from each track's first downbeat (checked: all 7,206 section starts in this library), so the suggestion is snapped to it: the overlap ends at A's last kick (rounded down to the phrase) and lasts as long as B's intro (8–32 bars), so B's main section arrives as A leaves.
* **Overlap measurements** use the stored per-bar features inside the two windows, relative to each track's own main section: bass presence (low share × bass fill), onset density, and the voice curve. Sections overlapping the windows come from track_segments.
* **Score** = weighted mean of the twelve criteria (weights in `transitions.WEIGHTS`, each scaled by its confidence: key and BPM confidence, downbeat confidence), mapped to 1–100. Accepted flags remove their criterion from the mean.
* **Preview.** FFmpeg decodes only the needed stretch of each file (`-ss`/`-t`) at 44.1 kHz and time-stretches the slave deck (`atempo`, WSOLA) or resamples it (vinyl). `atempo` shifts transients by a constant ~21 ms; the offset is measured at runtime on a synthetic kick train (per tempo ratio) and compensated, rather than hard-coded. Decks are split into three bands (zero-phase 4th-order Butterworth at 200 Hz / 2.5 kHz, mid = remainder, so bands sum back exactly) and each band follows its fader curve. B is loudness-matched by LUFS; the mix is scaled down if it would clip (no limiter).
* **Known limitation found here:** analysed beat grids are offset from the actual kicks by different amounts per track (measured −43 to +29 ms against a low-band kick detector; up to ~95 ms between two tracks). The preview's kick alignment compensates where both decks have a steady kick; the analyser's grid placement should be revisited (Phase 3 follow-up). Phase 8 measured it against Rekordbox's grids (below).

### As built (Phase 8)

* **Rekordbox import** (`rekordbox.py`): `master.db` is copied (with `-wal`/`-shm` if present) to `<data>/rekordbox/master-<time>.db` and only the copy is opened, with pyrekordbox (SQLCipher key read from the local Rekordbox install). Beat grids come from each track's ANLZ `.DAT` file (PQTZ: beat number, tempo, time per beat). `rekordbox.xml` is parsed with ElementTree (TEMPO entries are expanded to beats). Matching: NFC-normalised path, then file name + size when unique. The mirror tables are replaced on each import, after a database backup.
* **Grid comparison**: for every matched, analysed track, the median signed distance from each of our beats to Rekordbox's nearest beat (wrapped to ±½ beat), and the share of our downbeats that land within 80 ms of a Rekordbox beat 1. On this library: median +1 ms but 80% between −33 and +62 ms; 39% within 10 ms; bar starts agree on 47% of tracks. Rekordbox is not ground truth, but it is the grid the players use, so exported cues follow it.
* **XML export** (`export.py`): Rekordbox's documented DJ_PLAYLISTS format (COLLECTION/TRACK with `file://localhost` percent-encoded Location, AverageBpm, Tonality as key name, Rating 0–255, optional TEMPO; POSITION_MARK Type 0 Num −1 for memory cues; PLAYLISTS/NODE tree keyed by TrackID). Mix cues come from `transitions.evaluate` plans (stored or suggested) via `bar_time`, then snapped to the nearest beat of a constant-tempo Rekordbox grid; a note is added when that beat is not Rekordbox's beat 1. Hot cues are written as POSITION_MARK Num 0–7 with Red/Green/Blue. Round-trip tested: the export re-imports with the same paths (including spaces and non-ASCII), playlist order, BPM, key, mix cues and hot cues.
* **Keeping Rekordbox's data in the XML** (`export.rb_data`, `tempo_segments`, `rekordbox_notes`): Rekordbox's Import Playlist skips tracks already in its collection, and Import To Collection replaces their cues and grid with the XML's. So each exported track that is in the Rekordbox import also gets its `rb_cues` (memory cues and loops as Num -1, hot cues and hot loops on the pads ARC leaves free; Type 4 + End for loops) and, unless our grid is chosen, its `rb_grids` beats as TEMPO entries: a new entry only where a constant tempo from the entry's first beat would miss a beat by more than 2 ms, Battito from the beat-in-bar. An ARC cue you set yourself wins its pad (reported in `replaced_pads`); an automatic one never takes a Rekordbox pad. `cues.rb_hot` makes automatic placement leave those pads free and `auto_bulk` skip tracks with Rekordbox hot cues. Result fields: `rekordbox_kept`, `replaced_pads`, `not_in_rekordbox_import`.
* **Update notice** (`updates.py`): the app's only network request. `GET https://api.github.com/repos/josephkatsitadze/arc/releases/latest` with a generic user agent, at most once every 24 h (when enabled, the default) or on "Check now"; certifi's CA bundle (the bundled Python has no system store). Stores `{enabled, checked_at, latest, error, dismissed}` in `<data>/updates.json`. Shows the release's "New in …" section; compares numeric versions; "Later" hides only that version; failures are kept as `error` with the last good answer. Only this repository's release pages are ever opened (`open <url>`). Nothing is downloaded or installed. API: `GET /update`, `POST /update/check`, `PUT /update/settings`, `POST /update/dismiss`, `POST /update/open`.
* **Mix mode** (`transitions.next_tracks`, `save_mix_cues`): scores every analysed track against A with the same `evaluate` as the Lab (~4 ms a pair, ~500 tracks in ~4 s). Before scoring it drops other copies of A (normalised title and artist without "original/extended mix", or similarity ≥ 0.98), tracks beyond `max_tempo_change` (1×, 2× and ½× considered), tracks outside the energy `direction` (lift ΔE ≥ 0.3, cool ΔE ≤ −0.3, hold |ΔE| ≤ 0.8), pairs rated ≤ 2★, and key clashes when `compatible_keys` (a clash the user accepted passes); counts per reason are returned. A saved custom plan for the pair is used. `save_mix_cues` puts "Out → B" on A and "In ← A" on B at the plan's bars, snapped like any cue, into the first empty pads; a cue already on that beat is reused, and nothing is written if either track has no free pad. API: `GET /transitions/next`, `POST /transitions/mix-cues`.
* **Hot cues** (`cues.py`): snapping uses Rekordbox's own beats from `rb_grids` when the track is in the Rekordbox import (so variable-tempo grids are exact), else a constant grid from Rekordbox's BPM and downbeat (older imports), else our analysed grid with downbeats from `bar_t`. API: `GET/PUT/DELETE /tracks/{id}/cues[/{num}]`, `POST /tracks/{id}/cues/from-rekordbox`. **Automatic cues** (`cues.auto_plan` / `auto_place` / `auto_bulk`, migration 0011 adds `auto` and `note`): candidates from `track_segments` labels (intro, drop, breakdown, build, outro; peak only when there is no drop) and `track_cues` (kick in, mix out), ranked intro > drop > breakdown > mix out > kick in > outro > build > peak, merged when within 2 bars, placed in track order into empty pads only. Drops, breakdowns and kick-ins are then moved to the downbeat (Rekordbox's, else any beat) within one bar where the low-band waveform steps up (or down) most; the intro goes to Rekordbox's first downbeat. Checked against 770 cues a DJ placed in Rekordbox: cues within 0.15 s of one of theirs went from 11% to 47% (drops), 9% to 29% (breakdowns), 18% to 40% (kick in), 20% to 46% (intro). `redo` deletes only `auto=1` cues; any edit sets `auto=0`. API: `GET/POST /tracks/{id}/cues/auto`, `POST /cues/auto` (backs up first); XML export option `auto_cues`.
* **Lossless check** (`analysis/quality.py`, a third analysis stage, version `q1`): up to 1,200 evenly spaced 4,096-sample frames (8,192 above 50 kHz) read at the native rate as int32 with soundfile (Essentia's AudioLoader for other formats). On loud frames, the **median** power spectrum per frequency (the 99th percentile was fooled by wideband clipping bursts in decoded MP3s), smoothed over ~120 Hz. Cut-off = the frequency above 10 kHz with the largest drop between the 150–600 Hz windows either side; "steep" = drop ≥ 25 dB with nothing above (≤ −55 dB re 1–6 kHz). Verdict: steep below 19.5 kHz → made from a lossy file; 19.5–20.7 kHz → possibly (low confidence); little energy at 12–15 kHz → can't judge; ≥ 88.2 kHz with content ending below 26 kHz → upsampled; 24-bit with the lowest set bit at 2¹⁶ → padded. Calibrated on LAME transcodes of a real track: 128 kbps cut-off 16.2 kHz (51 dB), 192 → 18.2 kHz (28 dB), 256 → 19.4 kHz (40 dB), 320 → 20.2 kHz ("possibly"); FFmpeg AAC 256 kbps showed no cliff (not detectable this way). Real files: 1,035 of 1,045 clean.
* **Duplicate removal** (`tidy.py`): groups from the exact/probable duplicates and the near-duplicate "same recording" groups; overlapping groups merge only when every normalised title matches, and sound-alike groups need lengths within 3 s (so a remix or an edit is never grouped with the original). `plan` validates (each id in a group, at least one copy left) and lists warnings; `trash` backs up the database, checks each file's size against the scan, moves it with `macos.move_to_trash` (NSFileManager; Finder's AppleScript needed an Automation permission prompt and was dropped), then moves set slots, crate entries, tags, rating and hot cues (if the kept copy has none) to the kept track and marks the row missing. `restore` moves a file back from the Trash and un-marks it.
* **Files**: written atomically (temp file + rename); an existing target is renamed `<name>.backup-<time>.<ext>`; paths inside `~/Library/Pioneer` are refused; only `.xml`/`.m3u8`/`.m3u` names are accepted.
* **USB**: `/Volumes` entries other than the Mac's internal disks, with `diskutil info` file system and free space. The device profile is deliberately conservative and labelled unverified for the XDJ-AZ. Copying runs in a background thread with progress, never overwrites a different file, and writes a relative M3U8.
* **Recovery** (`db.py`): `quick_check` at start; on failure the damaged files are renamed `library.damaged-<time>.db*`, the newest backup that passes `quick_check` is copied in with SQLite's backup API, and `/health` reports what happened. `restore()` checks the chosen backup, backs up the current database, copies, then runs pending migrations. A daily backup is taken at start if the newest is over 24 h old.
- **UI theme** (December 2026): palette Midnight Dreams #002233, Neptune's Wrath #11425D, Cheviot #F6F2E8, Grape Mist #C5C0C9, Pacific Panorama #C0D6EA, Isotonic Water #DDFF55 (accent). CSS variables in `ui/src/styles.css`; canvas and SVG colours in `ui/src/theme.ts`. The sidebar is grouped by workflow (Your music · Build a set · Take it out) with a one-line hint per screen; the app opens on Overview.

## 6. Application structure

```
arc/
  docs/ARCHITECTURE.md        ← this file
  engine/                     ← Python analysis service (uv project, Python 3.12)
    djint/
      config.py               paths, constants
      db.py                   connection, migrations, backups
      migrations/             0001_init … 0006_rekordbox
      scanner.py              folder walk, change detection, metadata, artwork, duplicates
      jobs.py                 background job runner
      server.py               FastAPI endpoints
      __main__.py             CLI: serve, scan, analyse, rescore, validate, models …
      analysis/               analyzer.py (DSP), ml.py (models), models.py (download/verify),
                              runner.py (process pool, stages), keys.py
      dna.py                  energy/drive/groove/texture interpretation, overrides, validation
      mood.py                 13 mood axes, vocal class, style
      explorer.py             filters, similarity, overlooked, near-duplicates
      userdata.py             tags, crates, ratings
      sets.py                 set briefs, presets, stages, target curves, slot storage
      architect.py            recommendations (10 criteria, reasons, problems), peak/valley analysis
      transitions.py          transition scoring, flags, overrides, suggested mix points, next-track ranking (mix mode), mix cues
      preview.py              rendered two-deck preview (FFmpeg decode/stretch, 3-band EQ automation, kick alignment)
      tidy.py                 lossless-check summary; duplicate review, removal plan, move to Trash, restore
      macos.py                NSFileManager move-to-Trash through the Objective-C runtime (ctypes)
      analysis/quality.py     lossless check: spectral cut-off and cliff, upsampling, padded bit depth
      rekordbox.py            read-only import from master.db (copy) or rekordbox.xml; grid comparison
      export.py               M3U8, Rekordbox XML (with mix cues and hot cues), USB check/copy, export history
      cues.py                 hot cues A-H: snap grid (Rekordbox's beats, else ours), edit, copy from Rekordbox, automatic cues
      bench.py                timing of UI-facing operations on the real library
    tests/
  ui/                         ← React + TS (Vite)
    src/
      api.ts                  typed client for the engine
      views/                  Dashboard, Library, … one file per screen
      components/
    src-tauri/                ← Tauri 2 shell: window, folder dialog, engine lifecycle
```

### UI navigation

1. **Overview** (file: Dashboard.tsx): "Needs your attention", folders, scan progress, library health (formats, sample rates, errors, duplicates, analysis coverage)
2. **Library**: dense, virtualised track table; search, sort, filter; detail inspector with editable metadata
3. **Track DNA**: per-track profile, waveform, structure, radar ✅
4. **Explorer**: multi-axis filters, similarity, overlooked tracks, near-duplicates ✅
5. **Set Architect**: brief, spine canvas, curves, slot recommendations, peak/valley analysis ✅
6. **Transition Lab**: pair scoring with explanations, mix points, rendered two-deck audio preview, Mix mode (ranked next tracks, phrase-aligned mix cues) ✅
7. **Rekordbox & USB** (file: Export.tsx): Rekordbox import, Rekordbox XML, M3U8, USB preparation, backups ✅


---

## 7. Technical risks

| Risk | Impact | Mitigation |
|---|---|---|
| Mood/emotion axes are not reliably measurable with off-the-shelf models | The "DNA" feels arbitrary | Show confidence; ship energy/drive (measurable) first; learn per-user calibration from overrides; never present mood as fact |
| Essentia AGPL | Blocks closed-source distribution | Backend interface; permissive fallback path documented |
| Rekordbox 7 `master.db` is SQLCipher-encrypted and undocumented | Direct DB access is fragile and risky | **Read-only** via pyrekordbox for import; **write only via `rekordbox.xml`** (the documented import path). Never write to master.db. |
| Cue/beatgrid export compatibility | Grids may be offset in Rekordbox | XML `TEMPO`/`POSITION_MARK` supported; verify against your real library before claiming it works; default to letting Rekordbox analyse the grid |
| Analysis time | 1,000 tracks × ~6 min audio | Measured: DSP ~16 min and models ~40 min for 1,045 tracks on 10 workers (the original estimate of 3–5 min was too optimistic). Analysis is incremental, so this is a one-time cost; later additions take seconds per track. |
| TensorFlow on Apple Silicon for Essentia-TF models | Wheel availability varies | Mood models are optional; ONNX export of the same models is the fallback (onnxruntime has native arm64 + CoreML) |
| Transition preview needs real-time time-stretching | Hard in a browser | Phase 6: render the preview offline in the engine (Rubber Band for tempo match, EQ via SciPy biquads), then stream the rendered audio, so it is real audio and not a waveform mock-up. Interactive crossfader via Web Audio on two pre-stretched buffers. |
| Python packaging for a `.app` | Shipping Python is fiddly | Dev mode: Tauri launches `engine/.venv`. Release: `scripts/build-macos.sh` puts a relocatable Python 3.12 (uv's standalone build), the engine with the `uv.lock` versions and the models in `Contents/Resources/engine`; the app prefers it when present. Signed ad hoc (no notarisation without a paid Apple Developer ID), so the first open needs *Open Anyway*. |

---

## 8. Roadmap

| Phase | Deliverable | Exit test |
|---|---|---|
| 1 ✅ | This document | — |
| 2 ✅ | Tauri app, folders, recursive scan, metadata, artwork, SQLite, library view, overrides, exact duplicates, resumable incremental scans | Scan of `~/Music/DJ Library` (1,040 files) completes; rescan is incremental; no file touched |
| 3 ✅ | Essentia/librosa analysis workers; BPM/key/loudness/waveform; energy & drive curves; structure; Track DNA screen with confidence & editing | Against file tags: BPM 190/200 equal (+6 within 1 BPM); key 94/179 exact, +57 fifth/parallel/relative. Disagreements reviewed in the Dashboard validation panel |
| 4 ✅ | Explorer filters, similarity, custom tags, crates, ratings, near-duplicates (embedding-based instead of Chromaprint), overlooked tracks; model stage for mood/vocals/style | 12 tests with known inputs; checked in the app on the real library |
| 5 ✅ | Set briefs, 9 presets, spine canvas with editable target curves, slot recommendations with reasons/problems and alternative directions, peak/valley and narrative analysis | 12 tests on a synthetic library with known values; built and checked in the app on the real library |
| 6 ✅ | Transition scoring (12 criteria) + explanations and flags with creative overrides; adjustable mix points; offline-rendered two-track preview (key lock / vinyl, 3 approaches, EQ/bass swap, kick alignment) | 8 tests with synthetic tracks of known grids (beat placement measured in the rendered audio); checked in the app on the real library |
| 7 | ~~Set Critic~~: removed from the plan at your request (Dec 2026) | — |
| 8 (in progress) | ✅ Rekordbox import (read-only copy) and XML/M3U8 export, USB prep, backups/restore/recovery, benchmark, hot cue editor, lossless check, duplicate removal to the Trash. Self-contained `.app` and `.dmg` (bundled Python runtime and models). Still to do: the XML import checked in Rekordbox | 9 tests (XML import/round trip, grid offset measured to ±0.5 ms, cue snapping, refusals, USB profile, restore and recovery from a corrupted file); import of the real Rekordbox library (743/751 matched, master.db unchanged) |
