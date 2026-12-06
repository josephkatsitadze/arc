"""Paths and constants. Override the data directory with DJINT_HOME."""
from __future__ import annotations

import os
from pathlib import Path

ENGINE_VERSION = "0.4.0"
HOST = "127.0.0.1"
PORT = int(os.environ.get("DJINT_PORT", "47815"))

_home = os.environ.get("DJINT_HOME")
# Data stays in the "DJ Intelligence" folder from before the app was renamed ARC, so existing libraries are kept.
DATA_DIR = Path(_home) if _home else Path.home() / "Library" / "Application Support" / "DJ Intelligence"
LOG_DIR = Path(_home) / "logs" if _home else Path.home() / "Library" / "Logs" / "DJ Intelligence"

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
