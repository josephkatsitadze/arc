"""Key notation: parse Camelot (8A), Open Key (1m), and standard (Am, A minor, Ebmaj) into one form."""
from __future__ import annotations

import re

PITCHES = ["C", "Db", "D", "Eb", "E", "F", "Gb", "G", "Ab", "A", "Bb", "B"]
_ALIASES = {"C#": "Db", "D#": "Eb", "F#": "Gb", "G#": "Ab", "A#": "Bb", "Cb": "B", "E#": "F", "Fb": "E", "B#": "C"}
# Camelot number for each pitch class
_MINOR_CAMELOT = {"Ab": 1, "Eb": 2, "Bb": 3, "F": 4, "C": 5, "G": 6, "D": 7, "A": 8, "E": 9, "B": 10, "Gb": 11, "Db": 12}
_MAJOR_CAMELOT = {"B": 1, "Gb": 2, "Db": 3, "Ab": 4, "Eb": 5, "Bb": 6, "F": 7, "C": 8, "G": 9, "D": 10, "A": 11, "E": 12}
_CAM_MINOR = {v: k for k, v in _MINOR_CAMELOT.items()}
_CAM_MAJOR = {v: k for k, v in _MAJOR_CAMELOT.items()}
# display names DJs expect for minor keys
_MINOR_NAME = {"Gb": "F#m", "Db": "C#m", "Ab": "G#m"}


def norm_pitch(p: str) -> str | None:
    p = p[0].upper() + p[1:].replace("♯", "#").replace("♭", "b")
    p = _ALIASES.get(p, p)
    return p if p in PITCHES else None


def to_camelot(tonic: str, mode: str) -> str | None:
    t = norm_pitch(tonic)
    if not t:
        return None
    return f"{_MINOR_CAMELOT[t]}A" if mode == "minor" else f"{_MAJOR_CAMELOT[t]}B"


def name(camelot: str | None) -> str | None:
    """'8A' -> 'Am', '8B' -> 'C'."""
    if not camelot:
        return None
    n, letter = int(camelot[:-1]), camelot[-1]
    if letter == "A":
        t = _CAM_MINOR[n]
        return _MINOR_NAME.get(t, t + "m")
    return _CAM_MAJOR[n]


def parse(text: str | None) -> str | None:
    """Any common notation -> Camelot string, or None if unparseable."""
    if not text:
        return None
    s = text.strip()
    if len(s) > 16 and re.fullmatch(r"[A-Za-z0-9+/=]+", s):  # Mixed In Key stores base64 JSON
        import base64
        import json
        try:
            s = str(json.loads(base64.b64decode(s)).get("key", ""))
        except Exception:
            return None
    s = s.split(";")[0].split("/")[0].strip()
    m = re.fullmatch(r"0?(\d{1,2})\s*([ABab])", s)
    if m and 1 <= int(m.group(1)) <= 12:
        return f"{int(m.group(1))}{m.group(2).upper()}"
    m = re.fullmatch(r"0?(\d{1,2})\s*([mdMD])", s)  # Open Key: 1m = Am = 8A, 1d = C = 8B
    if m and 1 <= int(m.group(1)) <= 12:
        n = (int(m.group(1)) + 6) % 12 + 1
        return f"{n}{'A' if m.group(2).lower() == 'm' else 'B'}"
    m = re.fullmatch(r"([A-Ga-g])\s*([#b♯♭]?)\s*(m|min|minor|maj|major|M)?", s.replace("-", " ").strip(), re.I)
    if m:
        tonic = m.group(1).upper() + (m.group(2) or "")
        q = m.group(3) or ""
        mode = "minor" if q == "m" or q.lower() in ("min", "minor") else "major"
        return to_camelot(tonic, mode)
    return None


def relation(a: str | None, b: str | None) -> str | None:
    """How two Camelot keys relate: same | relative | fifth | parallel | other."""
    if not a or not b:
        return None
    na, la, nb, lb = int(a[:-1]), a[-1], int(b[:-1]), b[-1]
    if a == b:
        return "same"
    if na == nb:
        return "relative"
    if la == lb and (abs(na - nb) in (1, 11)):
        return "fifth"
    if la != lb and ((la == "A" and (na + 3 - 1) % 12 + 1 == nb) or (la == "B" and (na - 3 - 1) % 12 + 1 == nb)):
        return "parallel"
    return "other"
