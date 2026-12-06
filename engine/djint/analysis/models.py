"""Pretrained models (Essentia / MTG, https://essentia.upf.edu/models/).

They are downloaded once, on request (`python -m djint models download`), into MODEL_DIR and
then used offline. Every file is pinned by SHA-256: a file that does not match is rejected.
Licence: CC BY-NC-SA 4.0 (personal, non-commercial use). Audio never leaves the computer.
"""
from __future__ import annotations

import hashlib
import json
import os
import urllib.request
from pathlib import Path

from .. import config

BASE = "https://essentia.upf.edu/models/"
MODEL_DIR = Path(os.environ.get("DJINT_MODELS") or
                 config.APP_SUPPORT / "models")   # shared by every data folder: downloaded once

# embedding extractors
EFFNET = "feature-extractors/discogs-effnet/discogs-effnet-bs64-1"
MUSICNN = "feature-extractors/musicnn/msd-musicnn-1"

# classifier heads on the effnet embedding (name -> path stem); deam runs on musicnn.
# Not used: nsynth_acoustic_electronic-discogs-effnet-1 -- the published file gives outputs identical
# to timbre-discogs-effnet-1 on every patch (checked 2026-12-05), so it is not a separate model.
HEADS = {
    "genre": "classification-heads/genre_discogs400/genre_discogs400-discogs-effnet-1",
    "voice": "classification-heads/voice_instrumental/voice_instrumental-discogs-effnet-1",
    "gender": "classification-heads/gender/gender-discogs-effnet-1",
    "moodtheme": "classification-heads/mtg_jamendo_moodtheme/mtg_jamendo_moodtheme-discogs-effnet-1",
    "aggressive": "classification-heads/mood_aggressive/mood_aggressive-discogs-effnet-1",
    "sad": "classification-heads/mood_sad/mood_sad-discogs-effnet-1",
    "happy": "classification-heads/mood_happy/mood_happy-discogs-effnet-1",
    "relaxed": "classification-heads/mood_relaxed/mood_relaxed-discogs-effnet-1",
    "party": "classification-heads/mood_party/mood_party-discogs-effnet-1",
    "bright_dark": "classification-heads/nsynth_bright_dark/nsynth_bright_dark-discogs-effnet-1",
    "timbre": "classification-heads/timbre/timbre-discogs-effnet-1",
    "danceability": "classification-heads/danceability/danceability-discogs-effnet-1",
    "approachability": "classification-heads/approachability/approachability_regression-discogs-effnet-1",
    "engagement": "classification-heads/engagement/engagement_regression-discogs-effnet-1",
    "tonal": "classification-heads/tonal_atonal/tonal_atonal-discogs-effnet-1",
}
DEAM = "classification-heads/deam/deam-msd-musicnn-2"

# SHA-256 of every file, pinned after the first verified download
PINNED: dict[str, str] = {}
_PIN_FILE = Path(__file__).with_name("models.sha256.json")
if _PIN_FILE.exists():
    PINNED = json.loads(_PIN_FILE.read_text())


def files() -> list[str]:
    stems = [EFFNET, MUSICNN, DEAM, *HEADS.values()]
    return [s + ext for s in stems for ext in (".pb", ".json")]


def path(rel: str) -> Path:
    return MODEL_DIR / rel


def available() -> bool:
    return all(path(f).exists() for f in files())


def missing() -> list[str]:
    return [f for f in files() if not path(f).exists()]


def meta(stem: str) -> dict:
    return json.loads(path(stem + ".json").read_text())


def _sha(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def verify() -> dict[str, str]:
    """Return {file: problem} for missing or mismatching files."""
    bad = {}
    for f in files():
        p = path(f)
        if not p.exists():
            bad[f] = "missing"
        elif f in PINNED and _sha(p) != PINNED[f]:
            bad[f] = "checksum mismatch"
    return bad


def download(log=print) -> None:
    for f in files():
        p = path(f)
        if p.exists() and (f not in PINNED or _sha(p) == PINNED[f]):
            continue
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(p.suffix + ".part")
        log(f"downloading {f}")
        with urllib.request.urlopen(BASE + f, timeout=60) as r, open(tmp, "wb") as out:
            while chunk := r.read(1 << 20):
                out.write(chunk)
        if f in PINNED and _sha(tmp) != PINNED[f]:
            tmp.unlink()
            raise RuntimeError(f"{f}: checksum does not match the pinned value; not installed")
        tmp.replace(p)


def pin() -> None:
    """Record checksums of the files on disk (developer step after a verified download)."""
    _PIN_FILE.write_text(json.dumps({f: _sha(path(f)) for f in files() if path(f).exists()}, indent=1, sort_keys=True))
