# DJ Intelligence

A local, offline macOS app that analyses a DJ library and helps build DJ sets. Built for Apple Silicon.

**Status:** Phase 2 of 8. The library foundation works: folders, recursive scanning, metadata, artwork, duplicates, manual corrections. Audio analysis (BPM, key, energy, drive, Track DNA) starts in Phase 3. Screens for later phases are in the sidebar and say clearly that they are not built yet.

Design and roadmap: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)

## Guarantees

- **Your music files are never modified.** They are opened read-only. Edits you make are stored in the app's database as overrides on top of the file tags.
- **Nothing leaves your Mac.** The engine listens on `127.0.0.1` only. No account, no cloud, no API key.
- **No invented values.** BPM and key shown today come from file tags written by other software and are labelled `tag`. This app has not analysed anything yet, and it says so.

## Requirements

Everything below is already installed on this Mac; listed for reinstalling.

| Tool | Install |
|---|---|
| Xcode Command Line Tools | `xcode-select --install` |
| Homebrew | https://brew.sh |
| uv (Python manager) | `brew install uv` |
| Node 20+ | `brew install node` (or nvm) |
| Rust | `brew install rust` (or rustup) |
| FFmpeg | `brew install ffmpeg` (fallback tag reader; preview rendering later) |

## First-time setup

```bash
cd dj-intelligence/engine && uv sync          # Python 3.12 venv + engine deps
cd ../ui && npm install                       # UI + Tauri CLI
```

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

## Licences

Phase 2 uses FastAPI and Uvicorn (MIT/BSD), mutagen (GPL-2.0+), Pillow (HPND), React (MIT), Tauri (MIT/Apache-2.0) and TanStack Virtual (MIT). Phase 3 adds **Essentia (AGPL-3.0)**; see the licensing section of the architecture document before ever distributing the app.
