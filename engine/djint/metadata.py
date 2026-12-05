"""Read-only tag and stream-info extraction with mutagen.

Files are opened read-only. Nothing here ever writes to a music file.
"""
from __future__ import annotations

import hashlib
import io
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import mutagen
from mutagen.flac import FLAC, Picture
from mutagen.id3 import ID3
from mutagen.mp4 import MP4

QUICK_HASH_CHUNK = 256 * 1024


@dataclass
class FileMeta:
    format: str | None = None
    codec: str | None = None
    sample_rate: int | None = None
    bit_depth: int | None = None
    bitrate: int | None = None
    channels: int | None = None
    duration: float | None = None
    audio_md5: str | None = None
    title: str | None = None
    artist: str | None = None
    album: str | None = None
    album_artist: str | None = None
    genre: str | None = None
    year: str | None = None
    label: str | None = None
    comment: str | None = None
    track_number: str | None = None
    isrc: str | None = None
    tag_bpm: float | None = None
    tag_key: str | None = None
    picture: bytes | None = field(default=None, repr=False)
    picture_mime: str | None = None


def quick_hash(path: Path, size: int) -> str:
    """SHA-1 over size + first and last 256 KB. Identifies a file across moves/renames cheaply."""
    h = hashlib.sha1(str(size).encode())
    with open(path, "rb") as f:
        h.update(f.read(QUICK_HASH_CHUNK))
        if size > 2 * QUICK_HASH_CHUNK:
            f.seek(-QUICK_HASH_CHUNK, io.SEEK_END)
            h.update(f.read(QUICK_HASH_CHUNK))
    return h.hexdigest()


def _clean(v: Any) -> str | None:
    if v is None:
        return None
    if isinstance(v, (list, tuple)):
        parts = [_clean(x) for x in v]
        parts = list(dict.fromkeys(p for p in parts if p))  # drop repeated values, keep order
        return "; ".join(parts) if parts else None
    if hasattr(v, "text"):  # ID3 frames
        return _clean(list(v.text))
    s = str(v).replace("\x00", " ").strip()
    return s or None


def _bpm(v: str | None) -> float | None:
    if not v:
        return None
    m = re.search(r"\d+(?:[.,]\d+)?", v)
    if not m:
        return None
    try:
        bpm = float(m.group(0).replace(",", "."))
    except ValueError:
        return None
    return bpm if 20 <= bpm <= 400 else None


# Vorbis comment keys (FLAC, Ogg, Opus) — lowercase
_VORBIS = {
    "title": ["title"],
    "artist": ["artist"],
    "album": ["album"],
    "album_artist": ["albumartist", "album artist", "album_artist"],
    "genre": ["genre"],
    "year": ["date", "year", "originaldate"],
    "label": ["label", "organization", "publisher"],
    "comment": ["comment", "description"],
    "track_number": ["tracknumber"],
    "isrc": ["isrc"],
    "bpm": ["bpm", "tempo"],
    "key": ["initialkey", "key"],
}
_ID3 = {
    "title": ["TIT2"], "artist": ["TPE1"], "album": ["TALB"], "album_artist": ["TPE2"],
    "genre": ["TCON"], "year": ["TDRC", "TYER", "TDOR"], "label": ["TPUB"],
    "track_number": ["TRCK"], "isrc": ["TSRC"], "bpm": ["TBPM"], "key": ["TKEY"],
}
_MP4 = {
    "title": ["\xa9nam"], "artist": ["\xa9ART"], "album": ["\xa9alb"], "album_artist": ["aART"],
    "genre": ["\xa9gen"], "year": ["\xa9day"], "comment": ["\xa9cmt"],
    "label": ["----:com.apple.iTunes:LABEL", "----:com.apple.iTunes:publisher"],
    "isrc": ["----:com.apple.iTunes:ISRC"],
    "key": ["----:com.apple.iTunes:initialkey", "----:com.apple.iTunes:KEY"],
}


def _first(tags: Any, keys: list[str]) -> str | None:
    for k in keys:
        try:
            if k in tags:
                v = tags[k]
                if isinstance(v, list) and v and isinstance(v[0], bytes):
                    v = [b.decode("utf-8", "replace") for b in v]
                c = _clean(v)
                if c:
                    return c
        except (KeyError, ValueError, TypeError):
            continue
    return None


def _apply(meta: FileMeta, get) -> None:
    meta.title = get("title")
    meta.artist = get("artist")
    meta.album = get("album")
    meta.album_artist = get("album_artist")
    meta.genre = get("genre")
    meta.year = get("year")
    meta.label = get("label")
    meta.comment = meta.comment or get("comment")
    meta.track_number = get("track_number")
    meta.isrc = get("isrc")
    meta.tag_bpm = _bpm(get("bpm"))
    meta.tag_key = get("key")


def _id3_extract(meta: FileMeta, tags: ID3) -> None:
    _apply(meta, lambda name: _first(tags, _ID3.get(name, [])))
    comms = tags.getall("COMM")
    texts = [c for c in comms if c.desc in ("", "Comment", "comment") and _clean(c)]
    if texts:
        meta.comment = _clean(texts[0])
    pics = tags.getall("APIC")
    if pics:
        front = next((p for p in pics if p.type == 3), pics[0])
        meta.picture, meta.picture_mime = bytes(front.data), front.mime


def read(path: Path) -> FileMeta:
    meta = FileMeta()
    audio = mutagen.File(path)  # read-only open
    if audio is None:
        raise ValueError("unrecognised or unsupported audio file")
    info = audio.info
    meta.format = path.suffix.lower().lstrip(".")
    meta.codec = type(audio).__name__.lower()
    meta.sample_rate = getattr(info, "sample_rate", None) or None
    meta.bit_depth = getattr(info, "bits_per_sample", None) or None
    meta.channels = getattr(info, "channels", None) or None
    length = getattr(info, "length", None)
    meta.duration = float(length) if length else None
    br = getattr(info, "bitrate", None)
    meta.bitrate = int(br) if br else None

    if isinstance(audio, FLAC):
        md5 = getattr(info, "md5_signature", 0)
        meta.audio_md5 = f"{md5:032x}" if md5 else None
        tags = audio.tags or {}
        _apply(meta, lambda name: _first(tags, _VORBIS.get(name, [])))
        if audio.pictures:
            p = next((p for p in audio.pictures if p.type == 3), audio.pictures[0])
            meta.picture, meta.picture_mime = bytes(p.data), p.mime
    elif isinstance(audio, MP4):
        tags = audio.tags or {}
        _apply(meta, lambda name: _first(tags, _MP4.get(name, [])))
        try:
            if "tmpo" in tags and tags["tmpo"]:
                meta.tag_bpm = _bpm(str(tags["tmpo"][0]))
            if "trkn" in tags and tags["trkn"]:
                n, tot = tags["trkn"][0]
                meta.track_number = f"{n}/{tot}" if tot else str(n)
            if "covr" in tags and tags["covr"]:
                c = tags["covr"][0]
                meta.picture = bytes(c)
                meta.picture_mime = "image/png" if c.imageformat == c.FORMAT_PNG else "image/jpeg"
        except (KeyError, ValueError, TypeError):
            pass
        codec = getattr(info, "codec", None)
        if codec:
            meta.codec = str(codec)
    elif isinstance(getattr(audio, "tags", None), ID3):
        _id3_extract(meta, audio.tags)
    elif audio.tags is not None:
        tags = audio.tags
        _apply(meta, lambda name: _first(tags, _VORBIS.get(name, [])))
        pics = getattr(audio, "pictures", None)
        if not pics and "metadata_block_picture" in tags:
            import base64
            try:
                pics = [Picture(base64.b64decode(tags["metadata_block_picture"][0]))]
            except Exception:
                pics = None
        if pics:
            meta.picture, meta.picture_mime = bytes(pics[0].data), pics[0].mime
    return meta


# ---- FFmpeg fallback ---------------------------------------------------------
# Some files have tag chunks mutagen rejects (e.g. a truncated ID3 chunk inside AIFF)
# while the audio is perfectly playable. ffprobe is far more tolerant.
_FF_KEYS = {
    "title": ["title"], "artist": ["artist"], "album": ["album"], "album_artist": ["album_artist", "albumartist"],
    "genre": ["genre"], "year": ["date", "year"], "label": ["label", "publisher", "organization"],
    "comment": ["comment", "description"], "track_number": ["track"], "isrc": ["isrc", "tsrc"],
    "bpm": ["tbpm", "bpm"], "key": ["tkey", "initialkey", "key"],
}


def read_ffprobe(path: Path) -> FileMeta:
    import json
    import subprocess

    r = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
        capture_output=True, text=True, timeout=60,
    )
    if r.returncode != 0:
        raise ValueError(f"ffprobe: {r.stderr.strip()[:200]}")
    data = json.loads(r.stdout)
    fmt = data.get("format", {})
    streams = data.get("streams", [])
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if a is None:
        raise ValueError("no audio stream")
    meta = FileMeta(format=path.suffix.lower().lstrip("."), codec=a.get("codec_name"))
    meta.sample_rate = int(a["sample_rate"]) if a.get("sample_rate") else None
    meta.bit_depth = int(a.get("bits_per_raw_sample") or a.get("bits_per_sample") or 0) or None
    meta.channels = a.get("channels")
    meta.duration = float(fmt["duration"]) if fmt.get("duration") else None
    meta.bitrate = int(fmt["bit_rate"]) if fmt.get("bit_rate") else None
    tags = {k.lower(): v for k, v in (fmt.get("tags") or {}).items()}
    _apply(meta, lambda name: next((_clean(tags[k]) for k in _FF_KEYS.get(name, []) if tags.get(k)), None))
    if any(s.get("disposition", {}).get("attached_pic") for s in streams):
        pic = subprocess.run(
            ["ffmpeg", "-v", "error", "-i", str(path), "-an", "-map", "0:v:0", "-c", "copy", "-f", "image2pipe", "-"],
            capture_output=True, timeout=60,
        )
        if pic.returncode == 0 and pic.stdout:
            meta.picture, meta.picture_mime = pic.stdout, "image/jpeg"
    return meta
