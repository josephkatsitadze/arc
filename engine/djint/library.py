"""Read/query side of the library: listing, stats, overrides, duplicates."""
from __future__ import annotations

import re
import sqlite3
from collections import defaultdict

EDITABLE_FIELDS = {"title", "artist", "album", "genre", "label", "year", "comment"}

LIST_COLUMNS = """
  id, e_title AS title, e_artist AS artist, e_album AS album, e_genre AS genre, e_label AS label,
  e_year AS year, duration, format, sample_rate, bit_depth, bitrate, tag_bpm, tag_key,
  artwork_id, date_added, missing, scan_error, override_count, rel_path, folder_id,
  bpm, key, energy, drive, bpm_confidence, key_confidence, key_alt, lufs, analysed, analysis_override_count,
  quality, quality_confidence
"""
SORTS = {
    "title": "e_title COLLATE NOCASE", "artist": "e_artist COLLATE NOCASE", "album": "e_album COLLATE NOCASE",
    "genre": "e_genre COLLATE NOCASE", "duration": "duration", "tag_bpm": "tag_bpm", "tag_key": "tag_key",
    "format": "format", "date_added": "date_added", "sample_rate": "sample_rate", "label": "e_label COLLATE NOCASE",
    "quality": "CASE quality WHEN 'lossy_source' THEN 0 WHEN 'suspect' THEN 1 WHEN 'upsampled' THEN 2 WHEN 'padded' THEN 3 "
               "WHEN 'inconclusive' THEN 4 WHEN 'lossy' THEN 5 WHEN 'genuine' THEN 6 END",
    "bpm": "bpm", "key": "CAST(key AS INTEGER) {dir} NULLS LAST, key", "energy": "energy", "drive": "drive",
}


def list_tracks(conn: sqlite3.Connection, q: str = "", sort: str = "artist", desc: bool = False,
                fmt: str | None = None, folder_id: int | None = None, include_missing: bool = True,
                limit: int = 100000, offset: int = 0) -> dict:
    where, args = ["1=1"], []
    if q:
        for term in q.split():
            like = f"%{term}%"
            where.append("(e_title LIKE ? OR e_artist LIKE ? OR e_album LIKE ? OR e_genre LIKE ? OR e_label LIKE ? OR rel_path LIKE ?)")
            args += [like] * 6
    if fmt:
        where.append("format = ?")
        args.append(fmt)
    if folder_id:
        where.append("folder_id = ?")
        args.append(folder_id)
    if not include_missing:
        where.append("missing = 0")
    direction = "DESC" if desc else "ASC"
    order = SORTS.get(sort, SORTS["artist"]).replace("{dir}", direction)
    w = " AND ".join(where)
    total = conn.execute(f"SELECT COUNT(*) FROM track_full WHERE {w}", args).fetchone()[0]
    rows = conn.execute(
        f"SELECT {LIST_COLUMNS} FROM track_full WHERE {w} ORDER BY {order} {direction} NULLS LAST, id LIMIT ? OFFSET ?",
        [*args, limit, offset],
    ).fetchall()
    return {"total": total, "tracks": [dict(r) for r in rows]}


def get_track(conn: sqlite3.Connection, track_id: int) -> dict | None:
    r = conn.execute("SELECT * FROM track_effective WHERE id=?", (track_id,)).fetchone()
    if not r:
        return None
    d = dict(r)
    d["overrides"] = {
        o["field"]: {"value": o["value"], "updated_at": o["updated_at"]}
        for o in conn.execute("SELECT field, value, updated_at FROM metadata_overrides WHERE track_id=?", (track_id,))
    }
    d["analysis"] = [dict(a) for a in conn.execute("SELECT * FROM analysis_status WHERE track_id=?", (track_id,))]
    d["duplicates"] = [
        dict(x) for x in conn.execute(
            "SELECT id, path, format, 'exact audio' AS kind FROM tracks WHERE audio_md5=? AND id!=? AND audio_md5 IS NOT NULL"
            " UNION SELECT id, path, format, 'identical file' FROM tracks WHERE quick_hash=? AND id!=? AND quick_hash IS NOT NULL",
            (d["audio_md5"], track_id, d["quick_hash"], track_id),
        )
    ]
    return d


def set_override(conn: sqlite3.Connection, track_id: int, field: str, value: str | None) -> None:
    if field not in EDITABLE_FIELDS:
        raise ValueError(f"field '{field}' is not editable")
    if value is None:
        conn.execute("DELETE FROM metadata_overrides WHERE track_id=? AND field=?", (track_id, field))
    else:
        conn.execute(
            "INSERT INTO metadata_overrides(track_id, field, value) VALUES (?,?,?)"
            " ON CONFLICT(track_id, field) DO UPDATE SET value=excluded.value, updated_at=datetime('now')",
            (track_id, field, value),
        )


def stats(conn: sqlite3.Connection) -> dict:
    one = lambda sql: conn.execute(sql).fetchone()[0]  # noqa: E731
    return {
        "tracks": one("SELECT COUNT(*) FROM tracks WHERE missing=0"),
        "missing": one("SELECT COUNT(*) FROM tracks WHERE missing=1"),
        "errors": one("SELECT COUNT(*) FROM tracks WHERE scan_error IS NOT NULL"),
        "total_duration_s": one("SELECT COALESCE(SUM(duration),0) FROM tracks WHERE missing=0"),
        "total_bytes": one("SELECT COALESCE(SUM(file_size),0) FROM tracks WHERE missing=0"),
        "with_artwork": one("SELECT COUNT(*) FROM tracks WHERE artwork_id IS NOT NULL AND missing=0"),
        "with_tag_bpm": one("SELECT COUNT(*) FROM tracks WHERE tag_bpm IS NOT NULL AND missing=0"),
        "with_tag_key": one("SELECT COUNT(*) FROM tracks WHERE tag_key IS NOT NULL AND missing=0"),
        "without_artist": one("SELECT COUNT(*) FROM track_effective WHERE (e_artist IS NULL OR e_artist='') AND missing=0"),
        "analysed": one("SELECT COUNT(*) FROM track_analysis a JOIN tracks t ON t.id=a.track_id WHERE t.missing=0"),
        "analysis_errors": one("SELECT COUNT(*) FROM analysis_status WHERE status='error'"),
        "formats": [dict(r) for r in conn.execute(
            "SELECT format, COUNT(*) n FROM tracks WHERE missing=0 GROUP BY format ORDER BY n DESC")],
        "resolutions": [dict(r) for r in conn.execute(
            "SELECT sample_rate, bit_depth, COUNT(*) n FROM tracks WHERE missing=0 AND sample_rate IS NOT NULL"
            " GROUP BY sample_rate, bit_depth ORDER BY n DESC")],
        "genres": [dict(r) for r in conn.execute(
            "SELECT e_genre AS genre, COUNT(*) n FROM track_effective WHERE missing=0 AND e_genre IS NOT NULL"
            " GROUP BY e_genre COLLATE NOCASE ORDER BY n DESC LIMIT 15")],
    }


_NOISE = re.compile(r"\((original|extended)( mix)?\)|\[(original|extended)( mix)?\]|original mix", re.I)
_PUNCT = re.compile(r"[^\w]+", re.U)


def _norm(s: str | None) -> str:
    s = _NOISE.sub(" ", s or "")
    return _PUNCT.sub(" ", s.lower()).strip()


def duplicates(conn: sqlite3.Connection) -> dict:
    """Exact = same decoded audio (FLAC MD5) or byte-identical file.
    Probable = same normalised artist+title and duration within 3 s (could still be different masters).
    Acoustic-fingerprint near-duplicates are Phase 4."""
    cols = "id, path, e_title AS title, e_artist AS artist, format, duration, sample_rate, bit_depth, file_size"
    groups: list[dict] = []
    claimed: set[int] = set()
    for kind, key in (("exact audio", "audio_md5"), ("identical file", "quick_hash")):
        for g in conn.execute(
            f"SELECT {key} k FROM tracks WHERE {key} IS NOT NULL AND missing=0 GROUP BY {key} HAVING COUNT(*)>1"
        ):
            members = [dict(r) for r in conn.execute(f"SELECT {cols} FROM track_effective WHERE {key}=? AND missing=0", (g["k"],))]
            ids = {m["id"] for m in members}
            if ids <= claimed:
                continue
            claimed |= ids
            groups.append({"kind": kind, "tracks": members})

    buckets: dict[str, list[dict]] = defaultdict(list)
    for r in conn.execute(f"SELECT {cols} FROM track_effective WHERE missing=0 AND e_title IS NOT NULL"):
        d = dict(r)
        if d["id"] in claimed:
            continue
        buckets[f"{_norm(d['artist'])}|{_norm(d['title'])}"].append(d)
    for members in buckets.values():
        if len(members) < 2:
            continue
        members.sort(key=lambda m: m["duration"] or 0)
        cluster = [members[0]]
        for m in members[1:]:
            if abs((m["duration"] or 0) - (cluster[-1]["duration"] or 0)) <= 3:
                cluster.append(m)
            else:
                if len(cluster) > 1:
                    groups.append({"kind": "probable", "tracks": cluster})
                cluster = [m]
        if len(cluster) > 1:
            groups.append({"kind": "probable", "tracks": cluster})
    return {"groups": groups, "count": len(groups)}
