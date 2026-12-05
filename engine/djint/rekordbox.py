"""Rekordbox import (Phase 8): read-only.

Two sources, both read without ever being written:
  * master.db (Rekordbox 6/7). It is SQLCipher-encrypted; pyrekordbox unlocks it with the key that is
    already on this Mac. We never open the live file: it is copied first (with its -wal/-shm journal
    if present) into the app's data folder, and the copy is what gets read.
  * rekordbox.xml, the file Rekordbox writes with File > Export Collection in xml format.

What is imported: the playlist tree, per-track Rekordbox BPM / key / rating / colour / comment / play
count, memory and hot cues, and Rekordbox's beat grid (first beat, downbeat, tempo). Tracks are
matched to this library by path, then by file name and size. Rekordbox values stay separate from our
measurements (labelled "rekordbox"); the beat grid is compared with ours, which is how the offset of
our grids gets measured against a reference.
"""
from __future__ import annotations

import json
import logging
import shutil
import sqlite3
import unicodedata
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from urllib.parse import unquote, urlparse

import numpy as np

from . import config, userdata
from .analysis.keys import parse as parse_key

log = logging.getLogger(__name__)

RB_DIR = Path.home() / "Library" / "Pioneer" / "rekordbox"
SNAPSHOT_DIR = config.DATA_DIR / "rekordbox"
KEEP_SNAPSHOTS = 3
COLORS = {1: "Pink", 2: "Red", 3: "Orange", 4: "Yellow", 5: "Green", 6: "Aqua", 7: "Blue", 8: "Purple"}


def default_master() -> Path:
    return RB_DIR / "master.db"


def _nfc(p: str | None) -> str:
    return unicodedata.normalize("NFC", p or "")


# ------------------------------------------------------------------ sources ---
def snapshot(src: Path) -> Path:
    """Copy master.db (and its journal files) into the app's data folder. Only reads the original."""
    if not src.exists():
        raise ValueError(f"{src} does not exist")
    SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    dest = SNAPSHOT_DIR / f"master-{stamp}.db"
    shutil.copy2(src, dest)
    for suffix in ("-wal", "-shm"):
        j = src.with_name(src.name + suffix)
        if j.exists() and j.stat().st_size:
            shutil.copy2(j, dest.with_name(dest.name + suffix))
    olds = sorted(SNAPSHOT_DIR.glob("master-*.db"))
    for old in olds[: max(0, len(olds) - KEEP_SNAPSHOTS)]:
        for f in (old, old.with_name(old.name + "-wal"), old.with_name(old.name + "-shm")):
            f.unlink(missing_ok=True)
    return dest


def _grid_from(beats, times, bpms) -> dict:
    times = np.asarray(times, float)
    if times.size < 4:
        return {}
    beats = np.asarray(beats, int)
    bpms = np.asarray(bpms, float)
    down = times[beats == 1]
    return {"grid_bpm": float(bpms[0]) if bpms.size else None,
            "grid_variable": int(bpms.size > 1 and float(np.ptp(bpms)) > 0.01),
            "grid_first": float(times[0]), "grid_downbeat": float(down[0]) if down.size else None,
            "_times": times, "_beats": beats}


def read_master(path: Path | None = None) -> dict:
    """Read a snapshot of master.db. Returns the normalised structure used by store()."""
    try:
        from pyrekordbox import MasterDatabase
    except ImportError as ex:  # pragma: no cover
        raise RuntimeError("pyrekordbox is not installed (cd engine && uv sync)") from ex
    src = Path(path) if path else default_master()
    snap = snapshot(src)
    notes: list[str] = []
    try:
        mdb = MasterDatabase(path=str(snap), db_dir=str(src.parent))
    except Exception as ex:
        raise RuntimeError(f"could not unlock the Rekordbox database copy: {ex}. "
                           "Export rekordbox.xml from Rekordbox instead (File > Export Collection in xml format).") from ex
    tracks: dict[str, dict] = {}
    grids_failed = 0
    try:
        for c in mdb.get_content():
            rid = str(c.ID)
            key_raw = c.Key.ScaleName if c.Key is not None else None
            t = {"rb_id": rid, "path": c.FolderPath, "title": c.Title,
                 "artist": c.Artist.Name if c.Artist is not None else None,
                 "bpm": (c.BPM / 100.0) if c.BPM else None, "key_raw": key_raw, "key": parse_key(key_raw),
                 "rating": int(c.Rating or 0), "color": COLORS.get(int(c.ColorID or 0)) if str(c.ColorID or "0").isdigit() else None,
                 "comment": c.Commnt or None, "play_count": int(c.DJPlayCount or 0),
                 "date_added": str(c.StockDate or c.DateCreated or "") or None,
                 "length": float(c.Length) if c.Length else None, "size": c.FileSize, "cues": []}
            if c.AnalysisDataPath:
                try:
                    a = mdb.read_anlz_file(c, "DAT")
                    if a is not None and "PQTZ" in a.tag_types:
                        beats, bpms, times = a.get("beat_grid")
                        t.update(_grid_from(beats, times, bpms))
                except Exception:
                    grids_failed += 1
            tracks[rid] = t
        for q in mdb.get_cue():
            t = tracks.get(str(q.ContentID))
            if t is None:
                continue
            k = int(q.Kind or 0)
            loop = q.OutMsec is not None and q.OutMsec > 0
            t["cues"].append({"kind": ("hot_loop" if loop else "hot") if k else ("loop" if loop else "memory"),
                              "num": None if k == 0 else (k - 1 if k <= 3 else k - 2),
                              "start": q.InMsec / 1000.0, "end": q.OutMsec / 1000.0 if loop else None,
                              "name": q.Comment or None, "color": None})
        playlists = []
        for p in mdb.get_playlist():
            attr = int(p.Attribute or 0)
            kind = {1: "folder", 4: "smart"}.get(attr, "playlist")
            songs = sorted(p.Songs, key=lambda s: s.TrackNo or 0) if kind == "playlist" else []
            playlists.append({"rb_id": str(p.ID), "parent_id": None if str(p.ParentID) == "root" else str(p.ParentID),
                              "name": p.Name, "kind": kind, "seq": int(p.Seq or 0),
                              "tracks": [str(s.ContentID) for s in songs]})
            if kind == "smart":
                notes.append(f"“{p.Name}” is a smart playlist: its rules are not imported, only its name.")
    finally:
        try:
            mdb.close()
        except Exception:
            pass
    if grids_failed:
        notes.append(f"{grids_failed} beat grid file(s) could not be read.")
    return {"source": "master.db", "source_path": str(src), "snapshot_path": str(snap),
            "tracks": tracks, "playlists": playlists, "notes": notes}


def read_xml(path: Path) -> dict:
    """Read a rekordbox.xml collection export."""
    path = Path(path)
    if not path.exists():
        raise ValueError(f"{path} does not exist")
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError as ex:
        raise ValueError(f"not a readable XML file: {ex}") from ex
    if root.tag != "DJ_PLAYLISTS":
        raise ValueError("this is not a Rekordbox XML file (no DJ_PLAYLISTS root)")
    tracks: dict[str, dict] = {}
    by_loc: dict[str, str] = {}
    for el in root.iterfind("./COLLECTION/TRACK"):
        rid = el.get("TrackID") or el.get("Location")
        loc = el.get("Location") or ""
        u = urlparse(loc)
        fpath = unquote(u.path) if u.scheme == "file" else unquote(loc)
        key_raw = el.get("Tonality")
        def f(name):
            try:
                v = float(el.get(name) or "")
                return v if v > 0 else None
            except ValueError:
                return None
        rating = int(el.get("Rating") or 0)
        t = {"rb_id": rid, "path": fpath, "title": el.get("Name"), "artist": el.get("Artist"),
             "bpm": f("AverageBpm"), "key_raw": key_raw, "key": parse_key(key_raw),
             "rating": min(5, round(rating / 51)) if rating > 5 else rating,
             "color": None, "comment": el.get("Comments") or None, "play_count": int(el.get("PlayCount") or 0),
             "date_added": el.get("DateAdded"), "length": f("TotalTime"), "size": int(el.get("Size") or 0) or None,
             "cues": []}
        tempos = el.findall("TEMPO")
        if tempos:
            inizio = [float(x.get("Inizio") or 0) for x in tempos]
            bpms = [float(x.get("Bpm") or 0) for x in tempos]
            battito = [int(x.get("Battito") or 1) for x in tempos]
            # expand the (piecewise-constant) grid to individual beats
            end = (t["length"] or inizio[-1] + 600)
            times, beats = [], []
            for i, (t0, b, n) in enumerate(zip(inizio, bpms, battito)):
                t1 = inizio[i + 1] if i + 1 < len(inizio) else end
                if b <= 0:
                    continue
                k = np.arange(t0, t1, 60.0 / b)
                times.extend(k)
                beats.extend(((n - 1 + np.arange(len(k))) % 4) + 1)
            t.update(_grid_from(beats, times, bpms))
        for m in el.findall("POSITION_MARK"):
            num = int(m.get("Num") or -1)
            typ = int(m.get("Type") or 0)
            loop = typ == 4
            color = None
            if m.get("Red") is not None:
                color = "#{:02x}{:02x}{:02x}".format(int(m.get("Red")), int(m.get("Green")), int(m.get("Blue")))
            t["cues"].append({"kind": ("hot_loop" if loop else "hot") if num >= 0 else ("loop" if loop else "memory"),
                              "num": num if num >= 0 else None, "start": float(m.get("Start") or 0),
                              "end": float(m.get("End")) if m.get("End") else None,
                              "name": m.get("Name") or None, "color": color})
        tracks[rid] = t
        by_loc[loc] = rid
    playlists: list[dict] = []

    def walk(node, parent):
        for ch in node.findall("NODE"):
            typ = ch.get("Type")
            pid = f"{parent or 'root'}/{ch.get('Name')}/{len(playlists)}"
            if typ == "0":
                playlists.append({"rb_id": pid, "parent_id": parent, "name": ch.get("Name") or "", "kind": "folder",
                                  "seq": len(playlists), "tracks": []})
                walk(ch, pid)
            else:
                keyed_by_loc = ch.get("KeyType") == "1"
                ids = [by_loc.get(x.get("Key")) if keyed_by_loc else x.get("Key") for x in ch.findall("TRACK")]
                playlists.append({"rb_id": pid, "parent_id": parent, "name": ch.get("Name") or "", "kind": "playlist",
                                  "seq": len(playlists), "tracks": [i for i in ids if i in tracks]})

    root_node = root.find("./PLAYLISTS/NODE")
    if root_node is not None:
        walk(root_node, None)
    return {"source": "xml", "source_path": str(path), "snapshot_path": None,
            "tracks": tracks, "playlists": playlists, "notes": []}


# ------------------------------------------------------------------ storing ---
def _match(conn: sqlite3.Connection, tracks: dict[str, dict]) -> None:
    rows = conn.execute("SELECT id, path, file_size FROM tracks WHERE missing=0").fetchall()
    by_path = {_nfc(r["path"]): r["id"] for r in rows}
    by_name: dict[str, list] = {}
    for r in rows:
        by_name.setdefault(_nfc(Path(r["path"]).name).lower(), []).append(r)
    for t in tracks.values():
        tid = by_path.get(_nfc(t["path"]))
        how = "path" if tid else None
        if tid is None and t["path"]:
            cands = by_name.get(_nfc(Path(t["path"]).name).lower(), [])
            if t.get("size"):
                cands = [r for r in cands if r["file_size"] in (None, t["size"])]
            if len(cands) == 1:
                tid, how = cands[0]["id"], "name"
        t["track_id"], t["match"] = tid, how


def compare_grid(ours: np.ndarray, downs: np.ndarray, rb_times: np.ndarray, rb_beats: np.ndarray) -> tuple[float | None, float | None]:
    """Median signed offset (ms) of our beats from Rekordbox's nearest beat, and the share of our
    downbeats that land on a Rekordbox beat 1."""
    if ours.size < 16 or rb_times.size < 16:
        return None, None
    lo, hi = max(ours[0], rb_times[0]), min(ours[-1], rb_times[-1])
    o = ours[(ours >= lo) & (ours <= hi)]
    if o.size < 16:
        return None, None
    i = np.clip(np.searchsorted(rb_times, o), 1, rb_times.size - 1)
    near = np.where(np.abs(rb_times[i] - o) < np.abs(rb_times[i - 1] - o), i, i - 1)
    d = (o - rb_times[near]) * 1000.0
    period = float(np.median(np.diff(rb_times))) * 1000.0
    d = (d + period / 2) % period - period / 2
    off = float(np.median(d))
    bar = None
    dn = downs[(downs >= lo) & (downs <= hi)]
    if dn.size >= 4:
        j = np.clip(np.searchsorted(rb_times, dn), 1, rb_times.size - 1)
        nj = np.where(np.abs(rb_times[j] - dn) < np.abs(rb_times[j - 1] - dn), j, j - 1)
        close = np.abs(rb_times[nj] - dn) < 0.08
        bar = float(np.mean((rb_beats[nj] == 1) & close))
    return off, bar


def store(conn: sqlite3.Connection, data: dict) -> dict:
    """Replace the Rekordbox mirror with this import and return the summary."""
    tracks = data["tracks"]
    _match(conn, tracks)
    from .dna import load_bars
    for t in tracks.values():
        if t.get("track_id") and t.get("_times") is not None:
            b = load_bars(t["track_id"])
            if b is not None and len(b.get("grid", [])) >= 16:
                t["grid_offset_ms"], t["grid_bar_match"] = compare_grid(
                    np.asarray(b["grid"], float), np.asarray(b.get("bar_t", []), float), t["_times"], t["_beats"])
    cols = ["rb_id", "track_id", "match", "path", "title", "artist", "bpm", "key", "key_raw", "rating", "color",
            "comment", "play_count", "date_added", "length", "grid_bpm", "grid_variable", "grid_first",
            "grid_downbeat", "grid_offset_ms", "grid_bar_match"]
    conn.execute("DELETE FROM rb_tracks")
    conn.execute("DELETE FROM rb_cues")
    conn.execute("DELETE FROM rb_playlists")
    conn.execute("DELETE FROM rb_playlist_tracks")
    conn.execute("DELETE FROM rb_grids")
    conn.executemany("INSERT INTO rb_grids(rb_id, times, beats) VALUES (?,?,?)",
                     [(t["rb_id"], np.asarray(t["_times"], "<f8").tobytes(), np.asarray(t["_beats"], "u1").tobytes())
                      for t in tracks.values() if t.get("track_id") and t.get("_times") is not None])
    conn.executemany(f"INSERT INTO rb_tracks({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                     [[t.get(c) for c in cols] for t in tracks.values()])
    ncues = 0
    for t in tracks.values():
        for q in t["cues"]:
            conn.execute("INSERT INTO rb_cues(rb_id, kind, num, start, end, name, color) VALUES (?,?,?,?,?,?,?)",
                         (t["rb_id"], q["kind"], q["num"], q["start"], q["end"], q["name"], q["color"]))
            ncues += 1
    for p in data["playlists"]:
        conn.execute("INSERT INTO rb_playlists(rb_id, parent_id, name, kind, seq) VALUES (?,?,?,?,?)",
                     (p["rb_id"], p["parent_id"], p["name"], p["kind"], p["seq"]))
        conn.executemany("INSERT INTO rb_playlist_tracks(playlist_id, position, rb_id) VALUES (?,?,?)",
                         [(p["rb_id"], i, r) for i, r in enumerate(p["tracks"])])
    matched = sum(1 for t in tracks.values() if t.get("track_id"))
    grids = sum(1 for t in tracks.values() if t.get("grid_first") is not None)
    conn.execute("INSERT INTO rb_imports(source, source_path, snapshot_path, tracks, matched, playlists, cues, grids, notes_json, imported_at)"
                 " VALUES (?,?,?,?,?,?,?,?,?, datetime('now','localtime'))",
                 (data["source"], data["source_path"], data["snapshot_path"], len(tracks), matched,
                  sum(1 for p in data["playlists"] if p["kind"] != "folder"), ncues, grids, json.dumps(data["notes"])))
    return summary(conn)


def import_from(conn: sqlite3.Connection, source: str, path: str | None = None) -> dict:
    data = read_master(Path(path) if path else None) if source == "master.db" else read_xml(Path(path or ""))
    return store(conn, data)


# ------------------------------------------------------------------ reading back ---
def summary(conn: sqlite3.Connection) -> dict:
    last = conn.execute("SELECT * FROM rb_imports ORDER BY id DESC LIMIT 1").fetchone()
    if last is None:
        return {"imported": False, "default_master": str(default_master()), "master_exists": default_master().exists()}
    last = dict(last)
    last["notes"] = json.loads(last.pop("notes_json") or "[]")
    cmp_rows = conn.execute(
        "SELECT r.bpm AS rb_bpm, r.key AS rb_key, a.bpm, a.key, r.grid_offset_ms, r.grid_bar_match "
        "FROM rb_tracks r JOIN track_analysis a ON a.track_id = r.track_id").fetchall()
    bpm_n = [r for r in cmp_rows if r["rb_bpm"] and r["bpm"]]
    bpm_eq = sum(1 for r in bpm_n if abs(r["rb_bpm"] - r["bpm"]) <= 0.5)
    bpm_half = sum(1 for r in bpm_n if abs(r["rb_bpm"] - r["bpm"]) > 0.5 and
                   min(abs(r["rb_bpm"] * 2 - r["bpm"]), abs(r["rb_bpm"] / 2 - r["bpm"])) <= 0.5)
    key_n = [r for r in cmp_rows if r["rb_key"] and r["key"]]
    key_eq = sum(1 for r in key_n if r["rb_key"] == r["key"])
    offs = np.array([r["grid_offset_ms"] for r in cmp_rows if r["grid_offset_ms"] is not None], float)
    bars = np.array([r["grid_bar_match"] for r in cmp_rows if r["grid_bar_match"] is not None], float)
    grid = None
    if offs.size:
        grid = {"n": int(offs.size), "median_ms": float(np.median(offs)),
                "p10_ms": float(np.percentile(offs, 10)), "p90_ms": float(np.percentile(offs, 90)),
                "within_10ms": float(np.mean(np.abs(offs) <= 10)), "within_20ms": float(np.mean(np.abs(offs) <= 20)),
                "downbeats_agree": float(np.mean(bars >= 0.9)) if bars.size else None}
    unmatched = [dict(r) for r in conn.execute(
        "SELECT title, artist, path FROM rb_tracks WHERE track_id IS NULL ORDER BY artist, title LIMIT 50")]
    return {"imported": True, "last": last, "default_master": str(default_master()),
            "master_exists": default_master().exists(),
            "compare": {"bpm": {"n": len(bpm_n), "equal": bpm_eq, "half_double": bpm_half},
                        "key": {"n": len(key_n), "equal": key_eq}, "grid": grid},
            "unmatched": unmatched,
            "unmatched_count": conn.execute("SELECT COUNT(*) FROM rb_tracks WHERE track_id IS NULL").fetchone()[0]}


def playlists(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        "SELECT p.*, (SELECT COUNT(*) FROM rb_playlist_tracks x WHERE x.playlist_id=p.rb_id) AS n, "
        "(SELECT COUNT(*) FROM rb_playlist_tracks x JOIN rb_tracks t ON t.rb_id=x.rb_id "
        " WHERE x.playlist_id=p.rb_id AND t.track_id IS NOT NULL) AS matched "
        "FROM rb_playlists p ORDER BY p.seq, p.name").fetchall()
    return [dict(r) for r in rows]


def playlist_tracks(conn: sqlite3.Connection, playlist_id: str) -> list[dict]:
    rows = conn.execute(
        "SELECT x.position, t.rb_id, t.track_id, t.title, t.artist, t.bpm, t.key, t.rating, t.path "
        "FROM rb_playlist_tracks x JOIN rb_tracks t ON t.rb_id=x.rb_id WHERE x.playlist_id=? ORDER BY x.position",
        (playlist_id,)).fetchall()
    return [dict(r) for r in rows]


def to_crate(conn: sqlite3.Connection, playlist_id: str, name: str | None = None) -> dict:
    p = conn.execute("SELECT * FROM rb_playlists WHERE rb_id=?", (playlist_id,)).fetchone()
    if p is None:
        raise ValueError("playlist not found (import again?)")
    ids = [r["track_id"] for r in playlist_tracks(conn, playlist_id) if r["track_id"]]
    seen: set[int] = set()
    ids = [i for i in ids if not (i in seen or seen.add(i))]
    crate = userdata.create_crate(conn, name or p["name"], "manual")
    userdata.crate_tracks(conn, crate["id"], ids)
    return {"crate": crate, "tracks": len(ids)}


def track_info(conn: sqlite3.Connection, track_id: int) -> dict | None:
    r = conn.execute("SELECT * FROM rb_tracks WHERE track_id=? LIMIT 1", (track_id,)).fetchone()
    if r is None:
        return None
    d = dict(r)
    d["cues"] = [dict(q) for q in conn.execute("SELECT kind, num, start, end, name, color FROM rb_cues WHERE rb_id=? ORDER BY start", (r["rb_id"],))]
    return d
