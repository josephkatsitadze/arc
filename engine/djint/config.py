"""Paths and constants. Override the data directory with DJINT_HOME."""
from __future__ import annotations

import os
from pathlib import Path

ENGINE_VERSION = "0.5.1"
HOST = "127.0.0.1"
PORT = int(os.environ.get("DJINT_PORT", "47815"))

_home = os.environ.get("DJINT_HOME")
LEGACY_NAME = "DJ Intelligence"   # the app's name before it became ARC
# Not just "ARC": macOS folder names ignore case, and ~/Library/Application Support/Arc belongs to the Arc browser.
FOLDER_NAME = "ARC DJ"
MOVED: list[str] = []             # what move_legacy() did at start-up, for the log


def move_legacy(new: Path, old: Path) -> Path:
    """Move a folder from the old app name to ARC's, keeping everything in it.

    One rename on the same disk: it either happens completely or not at all. If ARC's folder already
    exists, or the rename fails, nothing is moved or merged and the folder that holds the data is used,
    so a library is never split or lost."""
    if new.exists() or not old.exists():
        return new
    try:
        old.rename(new)
        MOVED.append(f"{old} -> {new}")
        return new
    except OSError as e:
        MOVED.append(f"kept {old}: could not rename ({e})")
        return old


_lib = Path.home() / "Library"
if _home:
    # a separate data folder (tests, experiments): never move or touch the real one
    DATA_DIR, LOG_DIR = Path(_home), Path(_home) / "logs"
    _arc, _old = _lib / "Application Support" / FOLDER_NAME, _lib / "Application Support" / LEGACY_NAME
    APP_SUPPORT = _arc if _arc.exists() or not _old.exists() else _old
else:
    DATA_DIR = move_legacy(_lib / "Application Support" / FOLDER_NAME, _lib / "Application Support" / LEGACY_NAME)
    LOG_DIR = move_legacy(_lib / "Logs" / FOLDER_NAME, _lib / "Logs" / LEGACY_NAME)
    APP_SUPPORT = DATA_DIR

DB_PATH = DATA_DIR / "library.db"
ARTWORK_DIR = DATA_DIR / "artwork"
BACKUP_DIR = DATA_DIR / "backups"
FEATURE_DIR = DATA_DIR / "features"
PREVIEW_DIR = DATA_DIR / "previews"   # rendered transition previews (disposable cache)
MAX_BACKUPS = 20

AUDIO_EXTENSIONS = {
    ".flac", ".wav", ".aiff", ".aif", ".mp3", ".m4a", ".aac", ".alac", ".ogg", ".opus", ".wma",
}
FOLDER_ART_NAMES = ("cover.jpg", "cover.png", "folder.jpg", "folder.png", "front.jpg", "artwork.jpg")


def ensure_dirs() -> None:
    for d in (DATA_DIR, ARTWORK_DIR, BACKUP_DIR, FEATURE_DIR, PREVIEW_DIR, LOG_DIR):
        d.mkdir(parents=True, exist_ok=True)


# An app opened from the Finder gets only the system PATH (/usr/bin:/bin:/usr/sbin:/sbin), so tools
# installed with Homebrew (ffmpeg, ffprobe) would not be found. Add Homebrew's folders (Apple Silicon,
# then Intel) after whatever PATH the engine was given.
EXTRA_TOOL_DIRS = ("/opt/homebrew/bin", "/usr/local/bin")


def extend_path(path: str | None, extra=EXTRA_TOOL_DIRS) -> str:
    parts = [p for p in (path or "").split(os.pathsep) if p]
    return os.pathsep.join(parts + [d for d in extra if d not in parts])


os.environ["PATH"] = extend_path(os.environ.get("PATH"))
