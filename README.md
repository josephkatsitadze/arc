# DJ Intelligence

A local, offline macOS app that analyses a DJ library and helps build DJ sets. Built for Apple Silicon.

**Status:** Phase 6 of 8. Working now:
- the library foundation (Phase 2);
- audio analysis and Track DNA (Phase 3);
- the Explorer, with mood and vocal detection, similarity, tags, crates, ratings, a library map and overlooked tracks (Phase 4);
- the Set Architect: set briefs, a spine of target curves, explained track recommendations and peak/valley analysis (Phase 5);
- the Transition Lab: every transition scored and explained, adjustable mix points, and a rendered audio preview of the real files (Phase 6).

Set Critic and Export are in the sidebar and say clearly that they are not built yet.

Design and roadmap: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)

## Guarantees

- **Your music files are never modified.** They are opened read-only. Edits you make are stored in the app's database as overrides on top of the file tags.
- **Nothing leaves your Mac.** The engine listens on `127.0.0.1` only. No account, no cloud, no API key.
- **No invented values.** Every BPM, key, energy, mood or vocal value is measured from the audio by this app, carries a confidence, and shows the inputs it came from. A track that has not been analysed says "not analysed". Tag BPM and key written by other software stay separate and are labelled `tag`.
- **You have the last word.** BPM, key, energy, drive, every mood axis, vocals and style can be corrected per track; corrections are stored as overrides and always win.

## Requirements

Everything below is already installed on this Mac; listed for reinstalling.

| Tool | Install |
|---|---|
| Xcode Command Line Tools | `xcode-select --install` |
| Homebrew | https://brew.sh |
| uv (Python manager) | `brew install uv` |
| Node 20+ | `brew install node` (or nvm) |
| Rust | `brew install rust` (or rustup) |
| FFmpeg | `brew install ffmpeg` (fallback tag reader; decodes and time-stretches the transition previews) |

## First-time setup

```bash
cd dj-intelligence/engine && uv sync --all-extras   # Python 3.12 venv, engine and analysis deps
uv run python -m djint models download              # once: the pretrained models (~34 MB)
cd ../ui && npm install                             # UI + Tauri CLI
```

`models download` fetches the Essentia models from essentia.upf.edu (one-time, about 34 MB) into `~/Library/Application Support/DJ Intelligence/models/`. Each file is checked against a pinned SHA-256 before it is installed. Only the model files are requested; nothing about your library is sent. After that everything runs offline.

Without the models, BPM, key, loudness, structure, energy and drive still work. Mood, vocals, style, sound similarity and the map need the models.

## Run

Desktop app (development, hot reload):

```bash
cd dj-intelligence/ui && npx tauri dev
```

Build a standalone `.app`:

```bash
cd dj-intelligence/ui && npx tauri build
open "src-tauri/target/release/bundle/macos/DJ Intelligence.app"
```

The app starts the engine itself from `engine/.venv`, and stops it when you quit. If an engine is already running on port 47815, the app reuses it. In Phase 2 the built `.app` still expects the project folder to stay where it is; a fully self-contained bundle (frozen engine) is part of Phase 8.

Browser-only development (no Rust needed):

```bash
cd dj-intelligence/engine && uv run python -m djint serve     # terminal 1
cd dj-intelligence/ui && npm run dev                          # terminal 2, then open http://localhost:5173
```

### Command line

```bash
cd dj-intelligence/engine
uv run python -m djint add "/Users/you/Music/DJ Library"
uv run python -m djint scan
uv run python -m djint analyse            # both stages; incremental and resumable (--limit N, --force)
uv run python -m djint rescore            # recompute energy/drive/mood from stored measurements
uv run python -m djint validate           # compare detected BPM/key with the file tags
uv run python -m djint models verify      # check model files against the pinned checksums
uv run python -m djint stats
uv run python -m djint duplicates
uv run pytest -q
```

## Where data lives

| | |
|---|---|
| Database | `~/Library/Application Support/DJ Intelligence/library.db` |
| Artwork cache | `~/Library/Application Support/DJ Intelligence/artwork/` |
| Backups | `~/Library/Application Support/DJ Intelligence/backups/` (before every migration and folder removal, and on demand) |
| Analysis features | `~/Library/Application Support/DJ Intelligence/features/<id>.npz`, `<id>.ml.npz` |
| Models | `~/Library/Application Support/DJ Intelligence/models/` (override with `DJINT_MODELS`) |
| Logs | `~/Library/Logs/DJ Intelligence/engine.log` |

Set `DJINT_HOME=/some/folder` to use a separate database, for example for testing.

## What Phase 2 does

- Add one or more music folders with the native macOS folder picker. Subfolders are scanned recursively; overlapping folders are refused.
- Reads FLAC, WAV, AIFF, MP3, M4A/ALAC/AAC, OGG and Opus. Files whose tags mutagen rejects (for example a broken ID3 chunk in an AIFF) fall back to FFmpeg.
- Extracts title, artist, release, album artist, genre, year, label, comment, track number, ISRC, BPM and key tags, duration, format, codec, sample rate, bit depth, bitrate and channels.
- Embedded or folder artwork, deduplicated and cached.
- **Incremental scans.** Unchanged files are skipped (by size and modification time), so a rescan of about 1,000 tracks takes under a second. An interrupted scan resumes where it stopped. Files that failed before are retried.
- **Move and rename detection.** A file that moves inside your library keeps its database row, so future analysis and edits follow it.
- **Missing files** are flagged, not deleted. A folder on an unplugged drive is reported as offline, and its tracks are kept.
- **Duplicates.** Exact matches use the audio checksum stored in the FLAC header or a byte-identical file; probable matches use the same artist and title with durations within 3 seconds. Nothing is deleted.
- Library view: virtualised table (thousands of rows), search, sort, format filter, ↑/↓ keyboard navigation, inspector with in-app playback of the original file, editable metadata with per-field revert, and Reveal in Finder.
- Dashboard: folders, live scan progress with cancel, library health, formats and resolutions, genre tags, duplicates, unreadable files, scan history, on-demand database backup.

Measured on this M2 Max with `~/Music/DJ Library` (1,045 files, 41 GB): first full scan 4.2 s; rescan 0.1 s; 0 unreadable after the FFmpeg fallback.

## What Phase 3 does (analysis and Track DNA)

- **Two analysis stages**, run in a pool of 10 worker processes:
  - **DSP:** BPM, beat grid, key, loudness, structure, energy and drive.
  - **Models:** sound embedding, mood, vocals and style.
- Each stage re-runs only when its version changes or the file changes. Analysis is resumable, and progress shows on the Dashboard.
- **BPM** comes from the beat tracker, checked against half and double time. The beat grid is aligned to the kick. A low-confidence BPM is shown with its alternatives.
- **Key** is estimated with two key profiles. When they disagree the key is marked uncertain and the second candidate is shown.
- **Structure:** sections (intro, groove, breakdown, build, drop, outro) snapped to 8-bar phrases, plus mix-in and mix-out points.
- **Energy and drive (1–10)** are built from measured loudness, density, kick and low-end movement. Each is ranked against your library and explains its inputs.
- **Track DNA screen:**
  - waveform timeline with sections, energy, drive and a vocal lane;
  - the 13-axis emotional-character radar, where clicking an axis shows its inputs and lets you set the value;
  - groove and texture descriptors, technical facts, and in-app playback.
- Measured against the file tags written by other software: BPM agrees on 190 of 200 tagged tracks (6 more within 1 BPM, 4 different). Key agrees exactly on 94 of 179, and is a fifth, parallel or relative key on 57 more.

## What Phase 4 does (library intelligence)

- **Explorer filters**, in any combination:
  - text, BPM range (optionally half/double time), harmonically compatible key;
  - energy, drive and length ranges;
  - the 13 mood axes (high or low);
  - vocals (instrumental, vocal samples, full vocals), style, groove, texture, genre tag;
  - rating, and your tags (require or exclude).
- **Sorting** by similarity, energy, drive, BPM, date added, rating, title or artist.
- **Similarity** is not BPM-and-key matching. It combines six aspects, each ranked against your library: sound (the audio embedding), mood, groove, energy, harmony and tempo. You can re-weight any aspect, and every result says why it matched (for example "sound closer than 95 % of the library; both high on hypnotic").
- **Mood, vocals and style** come from pretrained models, interpreted as ranks within your library, with a confidence capped at 75 % because they are models and not measurements. Vocals are classified from a per-second voice curve (instrumental, vocal samples or full vocals), which is also drawn on the timeline.
- **Tags, crates and ratings** are stored only in this app:
  - Tags can be added to one or many tracks.
  - Crates are manual, or smart (a saved filter).
- **Library map:** a 2-D projection (UMAP) of sound, mood, groove and energy. Nearby tracks share character. You can colour it by energy, drive, style, vocals or any mood axis; click a track to open its DNA, or ⌥-click to find similar tracks.
- **Overlooked tracks:** tracks you have never opened, rated, tagged or crated here, in three groups:
  - tracks that sound like your favourites;
  - tracks added longest ago;
  - sonic outliers.
  
  Play history arrives with the Rekordbox import in Phase 8.
- **Near-duplicates:**
  - *same recording*: a near-identical embedding with the same tempo and key, under a different name or encode;
  - *versions*: same artist and title once mix suffixes are stripped, each group with a measured verdict (same recording, different mixes, or same title but different audio).
  
  Nothing is ever deleted.

## What Phase 5 does (Set Architect)

- **Briefs and presets.** Nine presets (Dark & Hypnotic, Deep & Emotional, Energetic & Driving, Progressive Journey, Peak-Time Techno, Underground Groovy, Melodic & Cinematic, Warm-Up, Closing Set) fill in the brief. Every value stays editable: duration, number of tracks, styles, BPM range and start/end, energy start/peak/end, drive profile, emotional direction, atmosphere (want/avoid), vocals, breakdowns, structure, number of peaks, and the narrative stages.
- **Spine.** Target energy, drive and emotional-intensity curves plus BPM, generated from the brief. Drag points to draw your own curve; reset returns to the brief. Placed tracks are drawn over the targets, with peaks, valleys and transition marks.
- **Recommendations, never auto-fill.** Click a position to get candidates scored on ten criteria (character, energy, drive, emotion, groove, BPM, harmony, texture, structure, narrative). Each comes with the reasons it fits and the problems it has, plus alternatives in other directions. Nothing is placed until you place it.
- **Peak and valley analysis.** Flags early peaks, energy that stays high too long, missing contrast, too many dips, valleys that build anticipation, a repetitive second half, a disconnected closing, abrupt changes and key clashes. An unfinished set is judged so far: the ending is only judged once the last position is filled.
- Sets are stored in the app database (migration 0004). Your music files are not touched.

## What Phase 6 does (Transition Lab)

- **Every pair of consecutive tracks in a set is scored 1–100**, or any two tracks you pick. The score comes from twelve criteria: BPM difference, harmonic relationship, energy and drive difference, mood and groove compatibility, frequency density and bassline interaction in the overlap, vocal overlap, structural compatibility, available intro/outro and phrase alignment. Each criterion says why, in words.
- **Flags** for abrupt energy changes, conflicting basslines, vocal overlap, very similar tracks back to back, near-identical arrangements, harmonic clashes, off-phrase mix points and large tempo changes. None are rules: tick "intentional" and that criterion stops counting against the score (harmonic mixing is not mandatory).
- **Mix points.** The suggestion puts B's intro under A's last beat-driven bars, on the 4-bar phrase grid. Click either track's overview to move the mix-out or mix-in point (snaps to 4 bars; hold ⌥ for single bars) and choose the overlap length. Your choices are kept per pair.
- **Audio preview.** Renders both original files mixed (read-only, via FFmpeg) to a WAV in `<data>/previews`: beat-matched to A's or B's tempo with key lock or vinyl-style, B's downbeat on A's, loudness-matched, with three approaches to compare (long blend with bass swap, EQ blend, cut). Swap bar, B's level, pre/post-roll and a manual nudge are adjustable; switching versions keeps the playback position. The mix view shows both decks' real waveforms with the fader moves.
- **Beat alignment, measured.** Beat grids can sit tens of ms off the actual kicks (up to ~95 ms between tracks in this library). With "align kicks" on, the preview measures where each deck's kicks really are (A before the overlap, B after it) and moves B onto A's; when either deck has no steady kick there it uses the grids and says so. The nudge control is for your ears to have the final word.
- Tested with synthetic kick tracks of known tempo and phase: rendered kicks land within 12 ms (key lock) and 4 ms (vinyl) of the grid, and a grid deliberately misplaced by 60 ms is corrected to within 3 ms.

## Licences

Phase 2 uses FastAPI and Uvicorn (MIT/BSD), mutagen (GPL-2.0+), Pillow (HPND), React (MIT), Tauri (MIT/Apache-2.0) and TanStack Virtual (MIT).

Phase 3 adds:
- **Essentia and essentia-tensorflow (AGPL-3.0)**;
- librosa (ISC), NumPy and SciPy (BSD), soundfile (BSD).

Phase 4 adds scikit-learn (BSD) and umap-learn (BSD).

The **pretrained models (MTG, CC BY-NC-SA 4.0)** are for personal, non-commercial use. See the licensing section of the architecture document before ever distributing the app.
