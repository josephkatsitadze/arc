# ARC

A local, offline macOS app that analyses a DJ library and helps build DJ sets. Built for Apple Silicon.

**Status:** Phase 8 (the last) in progress. Phase 7, the Set Critic, was removed from the plan. Working now:
- the library foundation (Phase 2);
- audio analysis and Track DNA (Phase 3);
- the Explorer, with mood and vocal detection, similarity, tags, crates, ratings and overlooked tracks (Phase 4);
- the Set Architect: set briefs, a spine of target curves, explained track recommendations and peak/valley analysis (Phase 5);
- the Transition Lab: every transition scored and explained, adjustable mix points, a rendered audio preview of the real files, and Mix mode (drop in a track, get ranked next tracks with phrase-aligned cue points, audition the blends) (Phase 6);
- Rekordbox & USB (was Export): read-only Rekordbox import, Rekordbox XML and M3U8 export, USB preparation, backups with restore and automatic recovery, hot cues placed by hand or automatically at the intro, drops, breakdowns and mix-out point (Phase 8).

Still to do in Phase 8: checking the XML import in Rekordbox itself.

## Download

**[Download ARC for macOS](https://github.com/josephkatsitadze/arc/releases/latest)**: the `.dmg` on the latest release. It needs a Mac with Apple Silicon (M1 or later). Everything it needs is inside the app: its own Python engine and the pretrained models. Nothing else has to be installed, and it works offline.

**Updates.** From 0.5.1 on, ARC tells you when a new version is out: once a day it asks GitHub for the latest release (a plain request; nothing about you or your library is sent), shows a notice in the sidebar with what's new, and opens the download page when you click **Download**. It never downloads or installs anything by itself. Click the version line under the ARC logo to check now or turn the check off. Versions up to 0.5.0 don't have this: to hear about releases, watch the repository on GitHub (Watch › Custom › Releases).

1. Open the `.dmg` and drag **ARC** onto **Applications**.
2. Open ARC. **The first time**, macOS will refuse to open it, because ARC is not signed with a paid Apple Developer ID. Open **System Settings → Privacy & Security**, scroll down to the message about ARC and click **Open Anyway**, then confirm. You only need to do this once.
   If macOS instead says the app "is damaged", run this once in Terminal, then open ARC again:
   ```bash
   xattr -dr com.apple.quarantine /Applications/ARC.app
   ```
3. Optional: `brew install ffmpeg` for the transition previews in the Transition Lab and for reading tags in rare file formats. Everything else works without it.

Your library is stored in `~/Library/Application Support/ARC DJ/`, never inside the app, so you can replace the app with a newer version and keep everything.

The SHA-256 of each `.dmg` is published next to it on the release page.

Design and roadmap: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)

User guide (PDF, step by step): [docs/ARC-User-Guide.pdf](docs/ARC-User-Guide.pdf). Rebuild it after changes with `uv run --no-project --with reportlab --with svglib python docs/make_guide.py`.

## Guarantees

- **Your music files are never modified.** They are opened read-only. Edits you make are stored in the app's database as overrides on top of the file tags. The one exception is a duplicate you explicitly choose to remove: it is moved to the macOS Trash (never deleted), and can be restored from the app.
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
cd arc/engine && uv sync --all-extras   # Python 3.12 venv, engine and analysis deps
uv run python -m djint models download              # once: the pretrained models (~34 MB)
cd ../ui && npm install                             # UI + Tauri CLI
```

`models download` fetches the Essentia models from essentia.upf.edu (one-time, about 34 MB) into `~/Library/Application Support/ARC DJ/models/`. Each file is checked against a pinned SHA-256 before it is installed. Only the model files are requested; nothing about your library is sent. After that everything runs offline.

Without the models, BPM, key, loudness, structure, energy and drive still work. Mood, vocals, style and sound similarity need the models.

## Run

Desktop app (development, hot reload):

```bash
cd arc/ui && npx tauri dev
```

Build a standalone `.app`:

```bash
cd arc/ui && npx tauri build
open "src-tauri/target/release/bundle/macos/ARC.app"
```

This development build starts the engine from the project's `engine/.venv`, and stops it when you quit. If an engine is already running on port 47815, the app reuses it.

Build the downloadable app (self-contained `ARC.app` and `.dmg`, the same as on the release page):

```bash
cd arc && ./scripts/build-macos.sh
```

It puts a Python 3.12 runtime, the engine with the exact dependency versions from `engine/uv.lock`, and the pretrained models (checked against their pinned SHA-256) inside `ARC.app/Contents/Resources/engine`, signs the app ad hoc, and writes `dist/ARC-<version>-macos-arm64.dmg` with its SHA-256. It refuses to package if any file would contain a path of the build machine. The models must have been downloaded once first (see First-time setup).

Browser-only development (no Rust needed):

```bash
cd arc/engine && uv run python -m djint serve     # terminal 1
cd arc/ui && npm run dev                          # terminal 2, then open http://localhost:5173
```

### Command line

```bash
cd arc/engine
uv run python -m djint add "/Users/you/Music/DJ Library"
uv run python -m djint scan
uv run python -m djint analyse            # both stages; incremental and resumable (--limit N, --force)
uv run python -m djint rescore            # recompute energy/drive/mood from stored measurements
uv run python -m djint validate           # compare detected BPM/key with the file tags
uv run python -m djint models verify      # check model files against the pinned checksums
uv run python -m djint stats
uv run python -m djint duplicates
uv run python -m djint bench              # time the operations the UI waits on, on your library
uv run pytest -q
```

## Where data lives

| | |
|---|---|
| Database | `~/Library/Application Support/ARC DJ/library.db` |
| Artwork cache | `~/Library/Application Support/ARC DJ/artwork/` |
| Backups | `~/Library/Application Support/ARC DJ/backups/` (daily, before every migration, Rekordbox import and folder removal, and on demand; newest 20 kept) |
| Rekordbox snapshots | `~/Library/Application Support/ARC DJ/rekordbox/` (the copies of `master.db` that imports read; newest 3 kept) |
| Exports | `~/Music/ARC Exports/` by default (you choose the file) |
| Analysis features | `~/Library/Application Support/ARC DJ/features/<id>.npz`, `<id>.ml.npz` |
| Models | `~/Library/Application Support/ARC DJ/models/` (override with `DJINT_MODELS`) |
| Logs | `~/Library/Logs/ARC DJ/engine.log` |

The app used to be called DJ Intelligence. On its first start, ARC moves an existing `DJ Intelligence` data folder and log folder to these places (named *ARC DJ*, because macOS treats *ARC* and the Arc browser's *Arc* folder as the same name) in one step, with everything in them; if that cannot be done, it keeps using the old folder, so nothing is ever split or lost.

Set `DJINT_HOME=/some/folder` to use a separate database, for example for testing.

## What Phase 2 does

- Add one or more music folders with the native macOS folder picker. Subfolders are scanned recursively; overlapping folders are refused.
- Reads FLAC, WAV, AIFF, MP3, M4A/ALAC/AAC, OGG and Opus. Files whose tags mutagen rejects (for example a broken ID3 chunk in an AIFF) fall back to FFmpeg.
- Extracts title, artist, release, album artist, genre, year, label, comment, track number, ISRC, BPM and key tags, duration, format, codec, sample rate, bit depth, bitrate and channels.
- Embedded or folder artwork, deduplicated and cached.
- **Incremental scans.** Unchanged files are skipped (by size and modification time), so a rescan of about 1,000 tracks takes under a second. An interrupted scan resumes where it stopped. Files that failed before are retried.
- **Move and rename detection.** A file that moves inside your library keeps its database row, so future analysis and edits follow it.
- **Missing files** are flagged, not deleted. A folder on an unplugged drive is reported as offline, and its tracks are kept.
- **Duplicates.** Exact matches use the audio checksum stored in the FLAC header or a byte-identical file; probable matches use the same artist and title with durations within 3 seconds. Extra copies can be moved to the Trash from Explorer › Duplicates (see Phase 8).
- Library view: virtualised table (thousands of rows), search, sort, format filter, ↑/↓ keyboard navigation, inspector with in-app playback of the original file, editable metadata with per-field revert, and Reveal in Finder.
- Overview (was Dashboard): folders, live scan progress with cancel, library health, formats and resolutions, genre tags, duplicates, unreadable files, scan history, on-demand database backup.

Measured on this M2 Max with `~/Music/DJ Library` (1,045 files, 41 GB): first full scan 4.2 s; rescan 0.1 s; 0 unreadable after the FFmpeg fallback.

## What Phase 3 does (analysis and Track DNA)

- **Two analysis stages**, run in a pool of 10 worker processes:
  - **DSP:** BPM, beat grid, key, loudness, structure, energy and drive.
  - **Models:** sound embedding, mood, vocals and style.
- Each stage re-runs only when its version changes or the file changes. Analysis is resumable, and progress shows on the Overview page.
- **BPM** comes from the beat tracker, checked against half and double time. The beat grid is aligned to the kick. A low-confidence BPM is shown with its alternatives.
- **Key** is estimated with two key profiles. When they disagree the key is marked uncertain and the second candidate is shown.
- **Structure:** sections (intro, groove, breakdown, build, drop, outro) snapped to 8-bar phrases, plus mix-in and mix-out points.
- **Energy and drive (1–10)** are built from measured loudness, density, kick and low-end movement. Each is ranked against your library and explains its inputs.
- **Track DNA screen:**
  - waveform timeline with sections, energy, drive and a vocal lane;
  - the 13-axis emotional-character radar, where clicking an axis shows its inputs and lets you set the value;
  - groove and texture descriptors, technical facts, and in-app playback;
  - a **hot cue editor** (added in Phase 8): pads A–H with names and colours, a zoomed beat strip around the playhead, snap to beat / bar / free, nudge by beat or bar, keys 1–8 (Shift to set). Cues snap to Rekordbox's own beat grid (every beat, from the import, including tempo-changing grids) when the track is in the Rekordbox import, otherwise to ours. Rekordbox's existing cues show as ghosts and can be copied in. Stored in the app; exported to Rekordbox XML.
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
- **Mix mode** (the workflow: prepare the library, pick next tracks, audition, decide by ear). Drag a track from the Library onto deck A, or search for it. Every analysed track is scored against it (about 500 tracks in ~4 s) and the best are listed with the score, BPM and the tempo change needed (½× and 2× counted), key and harmonic relationship, energy change, where to mix out of A and into B (time and bar, on the 4-bar phrase grid) and any flags, key clashes in red. Filters: direction (any / lift / hold / cool down, by energy), maximum tempo change (±3/6/10%) and compatible keys only. Left out, with counts: other copies of the same song (same name, or sounding ≥ 98% alike), tracks outside the tempo range or energy direction, key clashes (when filtered), pairs you rated 2★ or less. ▶ renders the blend from the real files (4 bars before, 8 after) to hear melodic clashes; open a pair to adjust it, rate it and **Save mix cues**: an orange "Out → B" hot cue on A and an aqua "In ← A" cue on B, in empty pads only (nothing is overwritten; a cue already on that beat is reused). Your ratings, notes and accepted flags re-rank the list. The scores are a shortlist, not a verdict: the preview is there so your ears decide.
- Tested with synthetic kick tracks of known tempo and phase: rendered kicks land within 12 ms (key lock) and 4 ms (vinyl) of the grid, and a grid deliberately misplaced by 60 ms is corrected to within 3 ms.

## What Phase 8 does (Export)

- **Rekordbox import, read-only.** Reads Rekordbox 6/7's `master.db` through pyrekordbox from a *copy* made into the app's data folder (the original is only read by the copy; Rekordbox can stay open), or a `rekordbox.xml` you export from Rekordbox. Imports the playlist tree, Rekordbox's BPM, key, rating, colour, comment and play count, memory and hot cues, and Rekordbox's beat grids. Tracks are matched by path, then by file name and size. Rekordbox values stay separate from ours. Any playlist can be turned into a crate.
- **Our analysis against Rekordbox's**, on this library (743 of 751 Rekordbox tracks matched): BPM 708/742 within 0.5 (4 more at half/double), key 436/742 identical, beat grid 39% within 10 ms and 57% within 20 ms of Rekordbox's, bar start agreeing on 47% of tracks. The grid result confirms the Phase 6 finding and is why grid export is off by default.
- **Rekordbox XML export** of one or more sets/crates into a "ARC" folder: tags (with your overrides), our BPM and key (optional), your ratings, memory cues at each set's mix-out / mix-in points from the Transition Lab, and your hot cues A–H from Track DNA (name, colour). Rekordbox's Import Playlist leaves tracks already in its collection unchanged; to give them ARC's cues, select the playlist's tracks under rekordbox xml and choose Import To Collection (back up Rekordbox first). That replaces a track's cues and grid with the file's, so for every track in ARC's Rekordbox import the XML also carries its Rekordbox hot cues (on pads ARC doesn't use), memory cues, loops and beat grid (as TEMPO entries within 2 ms of Rekordbox's beats); automatic cues never take a pad you use in Rekordbox and skip tracks that have Rekordbox cues. Tracks ARC's Rekordbox import doesn't know are listed, because their Rekordbox cues can't be kept; cue colours read from Rekordbox's database aren't known and come back in the default colour. Cues are moved onto Rekordbox's grid (nearest beat) for imported tracks; where our bar and Rekordbox's bar disagree the export says so per track. Our beat grid can be written but is off by default. Import in Rekordbox via Preferences › Advanced › Database › rekordbox xml. **Not yet confirmed in Rekordbox itself.**
- **M3U8** export of a set or crate.
- **USB preparation.** Checks every file of a set against a conservative Pioneer profile (format, sample rate, bit depth; values above 48 kHz are "check", not confirmed for the XDJ-AZ) and the drive's file system (APFS/NTFS flagged), then optionally copies the files with a relative M3U8 to `<drive>/ARC/<set>/`. The full Pioneer USB library (`export.pdb`, waveforms for the players) is undocumented and is left to Rekordbox: import the XML, then export to the drive from Rekordbox.
- **Backups and recovery.** Integrity check (SQLite `quick_check`) at every start; a damaged database is moved aside (never deleted) and the newest good backup restored automatically, and the app says so. Any backup can be restored from the Export screen; the current state is backed up first. Tested by corrupting a database in the test suite.
- **Lossless check** (an analysis stage, ~0.3 s per track). Looks for the steep high-frequency cut-off that MP3 and AAC encoders leave (about 16 kHz at 128 kbps, 19–20.5 kHz at 256–320 kbps). The cut-off survives conversion to FLAC, WAV or AIFF; genuine recordings roll off gradually. Also flags 88.2/96 kHz files with nothing above ~24 kHz (upsampled) and 24-bit files that only use 16 bits (padded). Verdicts: no lossy traces, made from a lossy file (with the likely bitrate), possibly from a lossy file (a 256–320 kbps cut-off looks like a mastering filter, so this is never stated as fact), upsampled, padded, can't judge (too little high-frequency content). Shown as a Library column (sortable), in the inspector and Track DNA with the measurements, and on the Overview page. Calibrated on MP3 transcodes of real tracks: 128, 192 and 256 kbps detected, 320 kbps reported as "possibly"; FFmpeg's AAC at 256 kbps leaves no cut-off and is **not** detected. On this library: 1,035 no lossy traces, 3 made from a lossy file, 5 possibly, 2 padded.
- **Duplicate removal** (Explorer › Duplicates): exact (same decoded audio or identical file), probable (same artist/title, length within 3 s) and same-recording (sound embedding, same length) groups. Different mixes and edits are never grouped. Each group suggests which copy to keep: real lossless first, then resolution, then the copy in Rekordbox and your sets. Nothing is selected until you choose; a review lists every file, what is kept and warnings (in your Rekordbox collection, used in sets) before anything moves. Files go to the macOS Trash through NSFileManager (no permission prompt) and can be restored from the same screen; every group keeps at least one copy; the database is backed up first; set positions, crate entries, rating, tags and hot cues move to the kept copy. On this library: 126 groups, 7.3 GB in extra copies.
- **Nothing overwritten.** An export to an existing file name renames the old file first; the app refuses to write inside `~/Library/Pioneer`.
- **Performance** (`djint bench`, M2 Max, 1,045 tracks): library page 14 ms, search 10 ms, Explorer index 1.1 s (once, then cached), filter query 3 ms, similarity 6 ms, all transitions of an 11-track set 41 ms, an uncached transition preview 1.2 s, a set's Rekordbox XML 53 ms. Full analysis: DSP ~16 min and models ~40 min for the library (Phase 3/4 measurements), once.

## Licences

**ARC is free software under the GNU Affero General Public License v3.0** (see [LICENSE](LICENSE)). You may use, study, share and change it; if you share a changed version, or run one as a service for others, its source must be available under the same licence. AGPL-3.0 is required because ARC uses Essentia, which is AGPL-3.0.

The analysis models are **not** part of ARC. The app downloads them on request from the Music Technology Group (Universitat Pompeu Fabra), under CC BY-NC-SA 4.0: they may not be used commercially, so ARC as a whole must not be sold or used commercially while it relies on them.

### Third-party libraries

Phase 2 uses FastAPI and Uvicorn (MIT/BSD), mutagen (GPL-2.0+), Pillow (HPND), React (MIT), Tauri (MIT/Apache-2.0) and TanStack Virtual (MIT).

Phase 8 adds pyrekordbox (MIT) with SQLAlchemy (MIT) and sqlcipher3 (zlib), used only to read a copy of Rekordbox's database.

Phase 3 adds:
- **Essentia and essentia-tensorflow (AGPL-3.0)**;
- librosa (ISC), NumPy and SciPy (BSD), soundfile (BSD).

Phase 4 needs no extra libraries (the library map that used scikit-learn and umap-learn was removed in December 2026).

The **pretrained models (MTG, CC BY-NC-SA 4.0)** are for non-commercial use only; see above and the licensing section of the architecture document.
