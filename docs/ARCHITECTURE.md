# DJ Intelligence — Phase 1 Architecture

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
| **Chromaprint (`fpcalc`)** | LGPL-2.1 | via Homebrew | acoustic fingerprint for near-duplicate recordings | Phase 4 |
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

**Nothing leaves the computer.** The engine binds to 127.0.0.1 only. An optional LLM for written set critique (Phase 7) will be opt-in, will send **derived numbers and track names only, never audio**, and will say so in the UI. A local model (via Ollama/LM Studio, which you already have installed) is the default target.

---

## 3. File locations

| What | Where |
|---|---|
| Database | `~/Library/Application Support/DJ Intelligence/library.db` |
| Artwork cache | `~/Library/Application Support/DJ Intelligence/artwork/` (deduplicated by content hash) |
| Feature cache (Phase 3) | `~/Library/Application Support/DJ Intelligence/features/<track-id>.npz` |
| DB backups | `~/Library/Application Support/DJ Intelligence/backups/` (taken before every migration and on demand; last 20 kept) |
| Logs | `~/Library/Logs/DJ Intelligence/engine.log` (rotating) |

Override with `DJINT_HOME=/some/path` for testing.

**Music files are opened read-only. The engine never writes to a music file.** Manual corrections are stored in the database as overrides on top of the file's tags. Writing tags back to files (if ever wanted) will be a separate, explicit, per-file action with a backup.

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

### Designed for later phases (not created yet)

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
sets             id, name, brief_json, created_at, updated_at
set_slots        set_id, position, track_id NULL, stage, target_energy, target_drive,
                 target_mood_json, locked, notes, mix_in_s, mix_out_s
set_curves       set_id, kind, points_json          ← user-drawn target curves
transitions      from_track, to_track, score, breakdown_json, explanation, user_rating
rekordbox_links  track_id, rb_content_id, rb_path, imported_at   (read-only mirror)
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

---

## 6. Application structure

```
dj-intelligence/
  docs/ARCHITECTURE.md        ← this file
  engine/                     ← Python analysis service (uv project, Python 3.12)
    djint/
      config.py               paths, constants
      db.py                   connection, migrations, backups
      migrations/0001_init.sql
      scanner.py              folder walk, change detection, metadata, artwork, duplicates
      jobs.py                 background job runner (scan now; analysis in Phase 3)
      server.py               FastAPI endpoints
      cli.py                  `python -m djint scan <folder>` etc.
      analysis/               (Phase 3) measurement backends
      dna/                    (Phase 3–4) interpretation
      sets/                   (Phase 5–7) architect, transitions, critic
      export/                 (Phase 8) rekordbox xml, m3u8, USB prep
    tests/
  ui/                         ← React + TS (Vite)
    src/
      api.ts                  typed client for the engine
      views/                  Dashboard, Library, … one file per screen
      components/
    src-tauri/                ← Tauri 2 shell: window, folder dialog, engine lifecycle
```

### UI navigation

1. **Dashboard**: folders, scan progress, library health (formats, sample rates, errors, duplicates, analysis coverage)
2. **Library**: dense, virtualised track table; search, sort, filter; detail inspector with editable metadata
3. **Track DNA**: per-track profile, waveform, structure, radar *(Phase 3)*
4. **Explorer**: multi-axis filters, similarity, library map, overlooked tracks *(Phase 4)*
5. **Set Architect**: brief, spine canvas, curves, slot recommendations *(Phase 5)*
6. **Transition Lab**: pair scoring and real two-deck audio preview *(Phase 6)*
7. **Set Critic** *(Phase 7)*
8. **Export**: Rekordbox XML, M3U8, USB *(Phase 8)*

Screens that are not built yet are visible in the navigation but say clearly that they are not built. They do not pretend.

---

## 7. Technical risks

| Risk | Impact | Mitigation |
|---|---|---|
| Mood/emotion axes are not reliably measurable with off-the-shelf models | The "DNA" feels arbitrary | Show confidence; ship energy/drive (measurable) first; learn per-user calibration from overrides; never present mood as fact |
| Essentia AGPL | Blocks closed-source distribution | Backend interface; permissive fallback path documented |
| Rekordbox 7 `master.db` is SQLCipher-encrypted and undocumented | Direct DB access is fragile and risky | **Read-only** via pyrekordbox for import; **write only via `rekordbox.xml`** (the documented import path). Never write to master.db. |
| Cue/beatgrid export compatibility | Grids may be offset in Rekordbox | XML `TEMPO`/`POSITION_MARK` supported; verify against your real library before claiming it works; default to letting Rekordbox analyse the grid |
| Analysis time | 1,000 tracks × ~6 min audio | Estimate ~1–2 s/track/core for Stage A+B on M2 Max, so ~3–5 min for your library on 10 workers. Mood models (TF on CPU) add ~2–4 s/track. |
| TensorFlow on Apple Silicon for Essentia-TF models | Wheel availability varies | Mood models are optional; ONNX export of the same models is the fallback (onnxruntime has native arm64 + CoreML) |
| Transition preview needs real-time time-stretching | Hard in a browser | Phase 6: render the preview offline in the engine (Rubber Band for tempo match, EQ via SciPy biquads), then stream the rendered audio, so it is real audio and not a waveform mock-up. Interactive crossfader via Web Audio on two pre-stretched buffers. |
| Python packaging for a `.app` | Shipping Python is fiddly | Dev mode: Tauri launches `engine/.venv`. Phase 8: freeze the engine with PyInstaller as a Tauri sidecar, sign/notarise. |

---

## 8. Roadmap

| Phase | Deliverable | Exit test |
|---|---|---|
| 1 ✅ | This document | — |
| 2 ✅ | Tauri app, folders, recursive scan, metadata, artwork, SQLite, library view, overrides, exact duplicates, resumable incremental scans | Scan of `~/Music/DJ Library` (1,040 files) completes; rescan is incremental; no file touched |
| 3 | Essentia/librosa analysis workers; BPM/key/loudness/waveform; energy & drive curves; structure; Track DNA screen with confidence & editing | Detected BPM/key compared against your Rekordbox values on 100 tracks; disagreements reviewed |
| 4 | Explorer filters, similarity, custom tags, library map (UMAP of DNA), fingerprint near-duplicates, overlooked tracks | — |
| 5 | Set briefs, presets, spine canvas, curves, slot recommendations with explanations, peak/valley checks | — |
| 6 | Transition scoring + explanations; offline-rendered two-track preview with EQ/bass swap | — |
| 7 | Set Critic (rule-based analysis + optional local-LLM prose) | — |
| 8 | Rekordbox XML export/import, M3U8, USB prep, signed `.app`, recovery tests | Import XML into a **copy** of your Rekordbox library |
