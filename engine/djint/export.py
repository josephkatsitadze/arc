"""Export (Phase 8): playlists out of the app. Nothing here writes to a music file or to Rekordbox.

  * M3U8: plain playlist, absolute paths (or relative, next to copied files on a USB drive).
  * Rekordbox XML: the documented import path (Rekordbox > Preferences > Advanced > Database >
    rekordbox xml, then the "rekordbox xml" tree in the browser). One XML can hold several sets/crates
    under an "ARC" folder. Options:
      - bpm_key: write our measured BPM and key (otherwise Rekordbox's own analysis is used)
      - mix_cues: memory cues at the mix-out / mix-in points of each transition in a set,
        placed on Rekordbox's beat grid when the import knows it
      - grid: our beat grid as a TEMPO entry. Off by default: our grids are measurably offset
        from Rekordbox's (see the Rekordbox import comparison)
  * USB preparation: a check of every file against a device profile and the drive's file system,
    and an optional copy of the files plus a relative M3U8 to a folder on the drive.

Every export writes a new file; an existing file of the same name is moved aside first.
"""
from __future__ import annotations

import json
import os
import plistlib
import re
import shutil
import sqlite3
import subprocess
import threading
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

import numpy as np

from . import config, explorer, transitions
from .analysis.keys import name as key_name

EXPORT_DIR = Path.home() / "Music" / "ARC Exports"
FORBIDDEN = [Path.home() / "Library" / "Pioneer"]
KINDS = {"flac": "FLAC File", "mp3": "MP3 File", "wav": "WAV File", "aiff": "AIFF File", "aif": "AIFF File",
         "m4a": "M4A File", "aac": "M4A File", "alac": "M4A File"}

# Conservative profile for current Pioneer DJ players. NOT verified against the XDJ-AZ manual:
# values above it are reported as "check", not as errors.
DEVICE_PROFILE = {"name": "Pioneer DJ (conservative, unverified for XDJ-AZ)",
                  "formats": ["flac", "wav", "aiff", "aif", "mp3", "m4a", "aac"],
                  "sample_rates": [44100, 48000], "max_sample_rate": 96000, "bit_depths": [16, 24],
                  "filesystems_ok": ["msdos", "fat32", "exfat", "hfs"],
                  "filesystems_bad": ["apfs", "ntfs"]}


# ------------------------------------------------------------------ sources ---
def resolve(conn: sqlite3.Connection, source: str) -> dict:
    """'set:<id>' or 'crate:<id>' -> name and ordered track ids."""
    m = re.fullmatch(r"(set|crate):(\d+)", source or "")
    if not m:
        raise ValueError("source must be set:<id> or crate:<id>")
    kind, sid = m.group(1), int(m.group(2))
    if kind == "set":
        r = conn.execute("SELECT name FROM sets WHERE id=?", (sid,)).fetchone()
        if r is None:
            raise ValueError("set not found")
        ids = [x[0] for x in conn.execute("SELECT track_id FROM set_slots WHERE set_id=? AND track_id IS NOT NULL ORDER BY idx", (sid,))]
        return {"kind": "set", "id": sid, "name": r["name"], "track_ids": ids}
    r = conn.execute("SELECT name, kind, query_json FROM crates WHERE id=?", (sid,)).fetchone()
    if r is None:
        raise ValueError("crate not found")
    if r["kind"] == "smart":
        q = dict(json.loads(r["query_json"] or "{}"), limit=5000)
        ids = [t["id"] for t in explorer.query(conn, q)["tracks"]]
    else:
        ids = [x[0] for x in conn.execute("SELECT track_id FROM crate_tracks WHERE crate_id=? ORDER BY position", (sid,))]
    return {"kind": "crate", "id": sid, "name": r["name"], "track_ids": ids}


def sources(conn: sqlite3.Connection) -> list[dict]:
    out = [{"source": f"set:{r['id']}", "kind": "set", "name": r["name"], "count": r["n"]} for r in conn.execute(
        "SELECT s.id, s.name, (SELECT COUNT(track_id) FROM set_slots x WHERE x.set_id=s.id) AS n FROM sets s ORDER BY s.updated_at DESC")]
    for r in conn.execute("SELECT c.id, c.name, c.kind, (SELECT COUNT(*) FROM crate_tracks x WHERE x.crate_id=c.id) AS n "
                          "FROM crates c ORDER BY c.name COLLATE NOCASE"):
        out.append({"source": f"crate:{r['id']}", "kind": "smart crate" if r["kind"] == "smart" else "crate",
                    "name": r["name"], "count": None if r["kind"] == "smart" else r["n"]})
    return out


def _tracks(conn: sqlite3.Connection, ids: list[int]) -> dict[int, dict]:
    if not ids:
        return {}
    qs = ",".join("?" * len(set(ids)))
    rows = conn.execute(
        f"SELECT f.*, u.rating AS user_rating, r.rating AS rb_rating, r.grid_bpm AS rb_grid_bpm, "
        f"r.grid_downbeat AS rb_downbeat, r.grid_first AS rb_first, r.grid_variable AS rb_variable "
        f"FROM track_full f LEFT JOIN track_user u ON u.track_id=f.id "
        f"LEFT JOIN rb_tracks r ON r.rb_id = (SELECT rb_id FROM rb_tracks WHERE track_id=f.id LIMIT 1) "
        f"WHERE f.id IN ({qs})", list(set(ids))).fetchall()
    return {r["id"]: dict(r) for r in rows}


# ------------------------------------------------------------------ files ---
def _safe_name(s: str) -> str:
    s = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", s).strip(" .")
    return s[:120] or "export"


def _check_target(path: Path, exts: tuple[str, ...]) -> Path:
    path = Path(os.path.expanduser(str(path))).resolve()
    if path.suffix.lower() not in exts:
        raise ValueError(f"the file name must end in {' or '.join(exts)}")
    for f in FORBIDDEN:
        if path == f or f in path.parents:
            raise ValueError("refusing to write inside Rekordbox's own folder")
    if not path.parent.exists():
        raise ValueError(f"folder {path.parent} does not exist")
    return path


def _write(path: Path, data: bytes) -> str | None:
    """Atomic write. An existing file is moved aside (never deleted). Returns the backup path."""
    backup = None
    if path.exists():
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        b = path.with_name(f"{path.stem}.backup-{stamp}{path.suffix}")
        path.rename(b)
        backup = str(b)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)
    return backup


def _record(conn, kind, source, name, path, n, options, backup) -> int:
    cur = conn.execute("INSERT INTO exports(kind, source, name, path, tracks, options_json, backup_path, created_at) "
                       "VALUES (?,?,?,?,?,?,?, datetime('now','localtime'))",
                       (kind, source, name, str(path), n, json.dumps(options or {}), backup))
    return cur.lastrowid


def history(conn: sqlite3.Connection, limit: int = 30) -> list[dict]:
    out = []
    for r in conn.execute("SELECT * FROM exports ORDER BY id DESC LIMIT ?", (limit,)):
        d = dict(r)
        d["options"] = json.loads(d.pop("options_json") or "{}")
        d["exists"] = Path(d["path"]).exists()
        out.append(d)
    return out


def default_path(name: str, ext: str) -> str:
    return str(EXPORT_DIR / f"{_safe_name(name)}{ext}")


# ------------------------------------------------------------------ M3U8 ---
def m3u8_text(name: str, rows: list[dict], relative_to: Path | None = None) -> str:
    lines = ["#EXTM3U", f"#PLAYLIST:{name}"]
    for r in rows:
        who = " - ".join(x for x in (r.get("e_artist"), r.get("e_title")) if x) or Path(r["path"]).stem
        lines.append(f"#EXTINF:{int(round(r.get('duration') or 0))},{who}")
        lines.append(os.path.relpath(r["path"], relative_to) if relative_to else r["path"])
    return "\n".join(lines) + "\n"


def export_m3u8(conn: sqlite3.Connection, source: str, path: str | None = None) -> dict:
    src = resolve(conn, source)
    tr = _tracks(conn, src["track_ids"])
    rows = [tr[i] for i in src["track_ids"] if i in tr]
    if not rows:
        raise ValueError(f"“{src['name']}” has no tracks to export")
    if path is None:
        EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    target = _check_target(Path(path or default_path(src["name"], ".m3u8")), (".m3u8", ".m3u"))
    backup = _write(target, m3u8_text(src["name"], rows).encode("utf-8"))
    missing = [r["path"] for r in rows if not Path(r["path"]).exists()]
    eid = _record(conn, "m3u8", source, src["name"], target, len(rows), {}, backup)
    return {"id": eid, "path": str(target), "tracks": len(rows), "backup": backup, "missing": missing}


# ------------------------------------------------------------------ Rekordbox XML ---
def location(p: str) -> str:
    return "file://localhost" + quote(p, safe="/")


def _rb_snap(t: float, r: dict) -> tuple[float, str | None]:
    """Put a cue on Rekordbox's grid (nearest beat) when the import knows a constant-tempo grid.
    Returns the time and a note when Rekordbox would count the cue on another beat of the bar."""
    bpm, down = r.get("rb_grid_bpm"), r.get("rb_downbeat")
    if not bpm or down is None or r.get("rb_variable"):
        return t, None
    beat = 60.0 / bpm
    k = round((t - down) / beat)
    snapped = down + k * beat
    if abs(snapped - t) > beat / 2:
        return t, None
    pos = k % 4 + 1
    return snapped, (None if pos == 1 else f"beat {pos} of a bar on Rekordbox's grid")


def mix_cues(conn: sqlite3.Connection, ids: list[int], tracks: dict[int, dict]) -> tuple[dict[int, list[dict]], list[str]]:
    """Memory cues at each transition's mix points, from the plan in the Transition Lab."""
    cues: dict[int, list[dict]] = {}
    notes: list[str] = []
    if len(ids) < 2:
        return cues, notes
    ix = explorer.index(conn)
    decks: dict[int, dict | None] = {}

    def deck(tid):
        if tid not in decks:
            try:
                decks[tid] = transitions.deck(conn, ix, tid)
            except ValueError:
                decks[tid] = None
        return decks[tid]

    for a, b in zip(ids, ids[1:]):
        A, B = deck(a), deck(b)
        if A is None or B is None:
            notes.append(f"No mix cues for {tracks.get(a, {}).get('e_title')} → {tracks.get(b, {}).get('e_title')}: not analysed.")
            continue
        try:
            plan = transitions.evaluate(conn, a, b)["plan"]
        except ValueError as ex:
            notes.append(str(ex))
            continue
        for tid, D, bar, label in ((a, A, plan["out_bar"], f"Mix out → {tracks[b]['e_title'] or ''}"),
                                   (b, B, plan["in_bar"], f"Mix in ← {tracks[a]['e_title'] or ''}")):
            t0 = transitions.bar_time(D, bar)
            if t0 < 0:
                continue
            t, warn = _rb_snap(t0, tracks[tid])
            cues.setdefault(tid, []).append({"t": t, "name": label[:60], "bar": bar,
                                             "on_rb_grid": t != t0 or tracks[tid].get("rb_grid_bpm") is not None,
                                             "moved_ms": round((t - t0) * 1000, 1)})
            if warn:
                notes.append(f"“{tracks[tid]['e_title']}”: the {label.split(' ')[1]} cue (our bar {bar}) falls on {warn}; "
                             "our bar and Rekordbox's bar disagree on this track. Check it in Rekordbox.")
    return cues, notes


# ---- what Rekordbox already has for a track -------------------------------------------------------
# Rekordbox's playlist import ignores tracks already in its collection; "Import To Collection" updates
# them, and replaces their cues and beat grid with the XML's. So for every track ARC knows from the
# Rekordbox import, the XML carries Rekordbox's own cues, loops and grid as well, and that update can
# only add ARC's cues to free pads, never lose yours.
GRID_TOL_S = 0.002        # a TEMPO segment may drift at most 2 ms from Rekordbox's beats


def rb_data(conn: sqlite3.Connection, ids: list[int]) -> dict[int, dict]:
    """Per track in the Rekordbox import: its cues (all kinds) and its beat grid."""
    if not ids:
        return {}
    qs = ",".join("?" * len(ids))
    out: dict[int, dict] = {}
    for r in conn.execute(f"SELECT track_id, MIN(rb_id) AS rb_id FROM rb_tracks WHERE track_id IN ({qs}) GROUP BY track_id", ids):
        out[r["track_id"]] = {"rb_id": r["rb_id"], "cues": [], "grid": None}
    by_rb = {v["rb_id"]: k for k, v in out.items()}
    if not by_rb:
        return out
    q2 = ",".join("?" * len(by_rb))
    for c in conn.execute(f"SELECT rb_id, kind, num, start, end, name, color FROM rb_cues WHERE rb_id IN ({q2}) ORDER BY start", list(by_rb)):
        out[by_rb[c["rb_id"]]]["cues"].append(dict(c))
    for g in conn.execute(f"SELECT rb_id, times, beats FROM rb_grids WHERE rb_id IN ({q2})", list(by_rb)):
        t = np.frombuffer(g["times"], "<f8")
        if t.size >= 2:
            out[by_rb[g["rb_id"]]]["grid"] = (t.astype(float), np.frombuffer(g["beats"], "u1").astype(int))
    return out


def tempo_segments(times: np.ndarray, beat_in_bar: np.ndarray, tol: float = GRID_TOL_S) -> list[dict]:
    """Rekordbox's beats as XML TEMPO entries: a new entry only where the tempo changes, each beat within tol."""
    # The XML (like Rekordbox itself) holds a tempo to 0.01 BPM, so each segment is checked with its rounded
    # tempo: over a few hundred beats that rounding alone would otherwise drift by tens of ms.
    def fits(i: int, j: int) -> str | None:
        bpm = f"{60.0 / ((times[j] - times[i]) / (j - i)):.2f}"
        k = np.arange(i, j + 1)
        ok = np.max(np.abs(times[k] - (round(times[i], 3) + (k - i) * 60.0 / float(bpm)))) <= tol
        return bpm if ok else None

    out: list[dict] = []
    n, i = len(times), 0
    while i < n - 1:
        j, bpm = i + 1, fits(i, i + 1) or f"{60.0 / (times[i + 1] - times[i]):.2f}"
        lo, hi = j, n - 1                    # the longest run from beat i that one tempo covers (binary search)
        if fits(i, hi):
            j, bpm = hi, fits(i, hi)
        else:
            while hi - lo > 1:
                mid = (lo + hi) // 2
                if fits(i, mid):
                    lo = mid
                else:
                    hi = mid
            j, bpm = lo, fits(i, lo) or bpm
        out.append({"Inizio": f"{times[i]:.3f}", "Bpm": bpm, "Metro": "4/4",
                    "Battito": str(int(beat_in_bar[i]) if 1 <= int(beat_in_bar[i]) <= 4 else 1)})
        i = j
    return out


def _mark(el, name: str | None, start: float, num: int, end: float | None = None, color: str | None = None) -> None:
    a = {"Name": name or "", "Type": "4" if end else "0", "Start": f"{start:.3f}", "Num": str(num)}
    if end:
        a["End"] = f"{end:.3f}"
    if color and re.fullmatch(r"#[0-9a-fA-F]{6}", color):
        a.update(Red=str(int(color[1:3], 16)), Green=str(int(color[3:5], 16)), Blue=str(int(color[5:7], 16)))
    ET.SubElement(el, "POSITION_MARK", a)


def hot_cue_map(conn: sqlite3.Connection, ids: list[int]) -> dict[int, list[dict]]:
    from . import cues as hc
    return hc.for_tracks(conn, ids)


def build_xml(conn: sqlite3.Connection, srcs: list[dict], *, bpm_key: bool = True, cues: bool = True,
              grid: bool = False, hot_cues: bool = True) -> tuple[bytes, dict]:
    all_ids: list[int] = []
    for s in srcs:
        all_ids += s["track_ids"]
    tracks = _tracks(conn, all_ids)
    notes: list[str] = []
    cue_map: dict[int, list[dict]] = {}
    if cues:
        for s in srcs:
            if s["kind"] == "set":
                cm, nn = mix_cues(conn, [i for i in s["track_ids"] if i in tracks], tracks)
                notes += nn
                for k, v in cm.items():
                    cue_map.setdefault(k, []).extend(v)
    hot = hot_cue_map(conn, list(tracks)) if hot_cues else {}
    rbd = rb_data(conn, list(tracks))
    kept = {"tracks": 0, "hot": 0, "memory": 0, "grids": 0}
    replaced: list[str] = []          # pads where a cue you set in ARC takes the place of Rekordbox's
    no_colour = 0
    root = ET.Element("DJ_PLAYLISTS", Version="1.0.0")
    ET.SubElement(root, "PRODUCT", Name="ARC", Version=config.ENGINE_VERSION, Company="")
    coll = ET.SubElement(root, "COLLECTION", Entries=str(len(tracks)))
    grids_written = 0
    for tid in dict.fromkeys(i for i in all_ids if i in tracks):
        r = tracks[tid]
        rating = r["user_rating"] if r["user_rating"] is not None else (r["rb_rating"] or 0)
        a = {"TrackID": str(tid), "Name": r["e_title"] or Path(r["path"]).stem, "Artist": r["e_artist"] or "",
             "Album": r["e_album"] or "", "Genre": r["e_genre"] or "", "Label": r["e_label"] or "",
             "Kind": KINDS.get((r["format"] or "").lower(), (r["format"] or "").upper() + " File"),
             "Size": str(r["file_size"] or 0), "TotalTime": str(int(round(r["duration"] or 0))),
             "Year": (re.match(r"\d{4}", str(r["e_year"] or "")) or [""])[0], "BitRate": str(int((r["bitrate"] or 0) / 1000)),
             "SampleRate": str(r["sample_rate"] or 0), "Comments": r["e_comment"] or "",
             "Rating": str({0: 0, 1: 51, 2: 102, 3: 153, 4: 204, 5: 255}.get(int(rating or 0), 0)),
             "Location": location(r["path"])}
        if bpm_key:
            if r["bpm"]:
                a["AverageBpm"] = f"{r['bpm']:.2f}"
            if r["key"]:
                a["Tonality"] = key_name(r["key"]) or ""
        el = ET.SubElement(coll, "TRACK", a)
        rb = rbd.get(tid)
        if rb is not None:
            kept["tracks"] += 1
        if rb is not None and rb["grid"] is not None and not grid:
            for seg in tempo_segments(*rb["grid"]):          # Rekordbox's own grid, unchanged
                ET.SubElement(el, "TEMPO", seg)
            kept["grids"] += 1
        if grid and r["bpm"]:
            from .dna import load_bars
            b = load_bars(tid)
            if b is not None and len(b.get("bar_t", [])):
                ET.SubElement(el, "TEMPO", Inizio=f"{float(b['bar_t'][0]):.3f}", Bpm=f"{r['bpm']:.2f}", Metro="4/4", Battito="1")
                grids_written += 1
        rb_cues = rb["cues"] if rb is not None else []
        rb_mem = [q for q in rb_cues if q["kind"] in ("memory", "loop")]
        for q in rb_mem:                                      # your memory cues and loops from Rekordbox
            _mark(el, q["name"], q["start"], -1, q["end"], q["color"])
            kept["memory"] += 1
            no_colour += q["color"] is None
        for q in sorted(cue_map.get(tid, []), key=lambda q: q["t"]):
            if not any(abs(m["start"] - q["t"]) < 0.05 for m in rb_mem):   # Rekordbox already has a cue there
                _mark(el, q["name"], q["t"], -1)
        rb_pads = {q["num"]: q for q in rb_cues if q["kind"] in ("hot", "hot_loop") and q["num"] is not None and 0 <= q["num"] <= 7}
        ours = {h["num"]: h for h in hot.get(tid, [])}
        for num in range(8):
            h, q = ours.get(num), rb_pads.get(num)
            if h is not None and (q is None or not h.get("auto")):
                # your ARC cue; an automatic one never takes a pad you use in Rekordbox
                if q is not None and abs(q["start"] - h["start"]) > 0.05:
                    replaced.append(f"“{r['e_title'] or Path(r['path']).stem}” pad {'ABCDEFGH'[num]}")
                _mark(el, h["name"], h["start"], num, None, h["color"] or "#28e214")
            elif q is not None:
                _mark(el, q["name"], q["start"], num, q["end"], q["color"])
                kept["hot"] += 1
                no_colour += q["color"] is None
    pl = ET.SubElement(root, "PLAYLISTS")
    top = ET.SubElement(pl, "NODE", Type="0", Name="ROOT", Count="1")
    folder = ET.SubElement(top, "NODE", Type="0", Name="ARC", Count=str(len(srcs)))
    for s in srcs:
        ids = [i for i in s["track_ids"] if i in tracks]
        node = ET.SubElement(folder, "NODE", Name=s["name"], Type="1", KeyType="0", Entries=str(len(ids)))
        for i in ids:
            ET.SubElement(node, "TRACK", Key=str(i))
    ET.indent(root, space="  ")
    data = b'<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="utf-8")
    missing = [r["path"] for r in tracks.values() if not Path(r["path"]).exists()]
    no_rb_grid = sum(1 for k in cue_map if tracks[k].get("rb_grid_bpm") is None)
    if no_rb_grid:
        notes.append(f"{no_rb_grid} track(s) with mix cues are not in the Rekordbox import, so their cues use our grid "
                     "(which can be tens of ms off). Import your Rekordbox library first to put cues on Rekordbox's grid.")
    notes += rekordbox_notes(conn, tracks, rbd, kept, replaced, no_colour, bool(hot or cue_map))
    return data, {"tracks": len(tracks), "cues": sum(len(v) for v in cue_map.values()), "grids": grids_written,
                  "hot_cues": sum(len(v) for v in hot.values()), "rekordbox_kept": kept, "replaced_pads": replaced,
                  "not_in_rekordbox_import": [k for k in tracks if k not in rbd],
                  "missing": missing, "notes": notes,
                  "cue_list": [{"track_id": k, "title": tracks[k]["e_title"], **{x: q[x] for x in ("t", "name", "bar", "moved_ms")}}
                               for k, v in cue_map.items() for q in v]}


def rekordbox_notes(conn, tracks: dict, rbd: dict, kept: dict, replaced: list[str], no_colour: int, any_cues: bool) -> list[str]:
    notes: list[str] = []
    last = conn.execute("SELECT imported_at, source FROM rb_imports ORDER BY id DESC LIMIT 1").fetchone()
    missing = len(tracks) - len(rbd)
    if any_cues:
        notes.append("Tracks already in your Rekordbox collection only take these cues with Import To Collection: in "
                     "Rekordbox's rekordbox xml tree, open the playlist, select all its tracks, right-click › Import To "
                     "Collection. Back up Rekordbox first (File › Library › Backup Library).")
    if kept["tracks"]:
        notes.append(f"Kept from your Rekordbox library for {kept['tracks']} track(s): {kept['hot']} hot cue(s) on pads ARC "
                     f"doesn't use, {kept['memory']} memory cue(s) and loop(s), and {kept['grids']} beat grid(s), so Import To "
                     "Collection keeps them. "
                     + (f"From ARC's Rekordbox import of {last['imported_at']}: import again first if you changed cues in "
                        "Rekordbox since then." if last else ""))
    if missing:
        notes.append((f"ARC has no Rekordbox import, so it doesn't know the cues of these {missing} track(s). "
                      if last is None else
                      f"{missing} track(s) aren't in ARC's Rekordbox import, so ARC doesn't know their Rekordbox cues. ")
                     + "If they're in your Rekordbox collection, Import To Collection would replace their cues and grid "
                     "with this file's: import your Rekordbox library into ARC first (Rekordbox & USB › Import from "
                     "Rekordbox), then export again.")
    no_grid = kept["tracks"] - kept["grids"]
    if no_grid and kept["tracks"]:
        notes.append(f"{no_grid} track(s) in the Rekordbox import have no beat grid ARC could read, so this file has none for "
                     "them: Import To Collection may leave Rekordbox to analyse their grid again.")
    if replaced:
        notes.append(f"Your ARC cue replaces the Rekordbox cue on {len(replaced)} pad(s): " + ", ".join(replaced[:8])
                     + ("…" if len(replaced) > 8 else "") + ".")
    if no_colour:
        notes.append(f"{no_colour} Rekordbox cue(s) come back in Rekordbox's default colour: ARC can't read cue colours from "
                     "Rekordbox's database (an import from a rekordbox.xml export keeps them).")
    return notes


def export_xml(conn: sqlite3.Connection, source_ids: list[str], path: str | None = None, *, bpm_key: bool = True,
               cues: bool = True, grid: bool = False, name: str | None = None, hot_cues: bool = True,
               auto_cues: bool = False) -> dict:
    if not source_ids:
        raise ValueError("choose at least one set or crate")
    srcs = [resolve(conn, s) for s in source_ids]
    if not any(s["track_ids"] for s in srcs):
        raise ValueError("nothing to export: the chosen sets/crates are empty")
    label = name or (srcs[0]["name"] if len(srcs) == 1 else f"ARC {datetime.now():%Y-%m-%d}")
    if path is None:
        EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    target = _check_target(Path(path or default_path(label, ".xml")), (".xml",))
    auto = None
    if hot_cues and auto_cues:
        # tracks with no cues of your own get automatic ones first (saved in ARC as well, editable in Track DNA)
        from . import cues as hc
        ids = list(dict.fromkeys(i for s in srcs for i in s["track_ids"]))
        auto = hc.auto_bulk(conn, ids, "fill", only_without_cues=True)
    data, info = build_xml(conn, srcs, bpm_key=bpm_key, cues=cues, grid=grid, hot_cues=hot_cues)
    if auto is not None:
        info["auto_cues"] = auto
    backup = _write(target, data)
    opts = {"bpm_key": bpm_key, "cues": cues, "grid": grid, "hot_cues": hot_cues, "auto_cues": auto_cues, "sources": source_ids}
    eid = _record(conn, "rekordbox_xml", ",".join(source_ids), label, target, info["tracks"], opts, backup)
    return {"id": eid, "path": str(target), "backup": backup, **info}


# ------------------------------------------------------------------ USB ---
def volumes() -> list[dict]:
    out = []
    base = Path("/Volumes")
    for v in sorted(base.iterdir()) if base.exists() else []:
        if v.is_symlink() or not v.is_dir():
            continue
        info: dict = {"path": str(v), "name": v.name}
        try:
            p = plistlib.loads(subprocess.run(["diskutil", "info", "-plist", str(v)], capture_output=True, timeout=10).stdout)
            fs = (p.get("FilesystemType") or "").lower()
            info.update({"filesystem": fs, "filesystem_name": p.get("FilesystemName") or fs,
                         "removable": bool(p.get("Removable") or p.get("RemovableMedia") or p.get("Ejectable")),
                         "internal": bool(p.get("Internal")), "writable": bool(p.get("WritableVolume", True))})
        except Exception:
            info.update({"filesystem": None, "filesystem_name": "unknown", "removable": None})
        try:
            du = shutil.disk_usage(v)
            info.update({"free": du.free, "total": du.total})
        except OSError:
            pass
        fs = info.get("filesystem") or ""
        info["status"] = ("problem" if fs in DEVICE_PROFILE["filesystems_bad"] else
                          "ok" if fs in DEVICE_PROFILE["filesystems_ok"] else "check")
        info["fs_note"] = {"apfs": "APFS can't be read by Pioneer DJ players. Reformat as FAT32 or exFAT (erases the drive).",
                           "ntfs": "NTFS isn't supported by Pioneer DJ players.",
                           "msdos": "FAT32: files over 4 GB can't be stored (no audio track comes close)."}.get(fs)
        if info.get("internal") and not info.get("removable"):
            continue  # the Mac's own disks (e.g. the Recovery volume) are not USB targets
        out.append(info)
    return out


def usb_check(conn: sqlite3.Connection, source: str, volume: str | None = None) -> dict:
    src = resolve(conn, source)
    tr = _tracks(conn, src["track_ids"])
    rows = []
    for tid in src["track_ids"]:
        r = tr.get(tid)
        if r is None:
            continue
        issues = []
        level = "ok"
        fmt = (r["format"] or "").lower()
        if not Path(r["path"]).exists():
            issues.append("file is missing"); level = "problem"
        if fmt not in DEVICE_PROFILE["formats"]:
            issues.append(f"{fmt.upper() or 'unknown'} is not in the device profile"); level = "problem"
        sr, bd = r["sample_rate"] or 0, r["bit_depth"] or 0
        if sr > DEVICE_PROFILE["max_sample_rate"]:
            issues.append(f"{sr / 1000:g} kHz is above what Pioneer players play"); level = "problem"
        elif sr and sr not in DEVICE_PROFILE["sample_rates"]:
            issues.append(f"{sr / 1000:g} kHz: check that your player supports it (not confirmed for the XDJ-AZ)")
            level = "check" if level == "ok" else level
        if bd and bd not in DEVICE_PROFILE["bit_depths"] and fmt not in ("mp3", "m4a", "aac"):
            issues.append(f"{bd}-bit: Pioneer players play 16 and 24-bit"); level = "problem"
        rows.append({"id": tid, "title": r["e_title"], "artist": r["e_artist"], "format": fmt, "sample_rate": sr,
                     "bit_depth": bd, "size": r["file_size"] or 0, "level": level, "issues": issues, "path": r["path"]})
    total = sum(x["size"] for x in rows)
    vol = None
    if volume:
        vol = next((v for v in volumes() if v["path"] == volume), None)
        if vol is not None:
            vol["fits"] = (vol.get("free") or 0) > total * 1.02
    return {"source": source, "name": src["name"], "tracks": rows, "total_bytes": total, "volume": vol,
            "profile": DEVICE_PROFILE,
            "counts": {k: sum(1 for x in rows if x["level"] == k) for k in ("ok", "check", "problem")}}


_usb_job: dict = {"busy": False}
_usb_lock = threading.Lock()


def usb_status() -> dict:
    return dict(_usb_job)


def usb_copy(conn: sqlite3.Connection, source: str, volume: str) -> dict:
    """Copy a set's files (originals untouched) to <volume>/ARC/<name>/ with a relative M3U8."""
    vol = Path(volume)
    if not vol.is_dir() or vol.parent != Path("/Volumes"):
        raise ValueError("choose a mounted drive under /Volumes")
    chk = usb_check(conn, source, volume)
    v = chk["volume"] or {}
    if v.get("status") == "problem":
        raise ValueError(v.get("fs_note") or "this drive's file system isn't readable by Pioneer players")
    if not v.get("fits"):
        raise ValueError("not enough free space on the drive")
    files = [t for t in chk["tracks"] if Path(t["path"]).exists()]
    dest = vol / "ARC" / _safe_name(chk["name"])
    with _usb_lock:
        if _usb_job.get("busy"):
            raise ValueError("a copy is already running")
        _usb_job.clear()
        _usb_job.update({"busy": True, "done": 0, "total": len(files), "bytes": 0, "dest": str(dest), "error": None,
                         "skipped": 0, "name": chk["name"]})
    rows = _tracks(conn, [t["id"] for t in files])

    def run():
        try:
            dest.mkdir(parents=True, exist_ok=True)
            placed = []
            for t in files:
                srcp = Path(t["path"])
                out = dest / srcp.name
                if out.exists() and out.stat().st_size == srcp.stat().st_size:
                    _usb_job["skipped"] += 1
                else:
                    n = 2
                    while out.exists():
                        out = dest / f"{srcp.stem} ({n}){srcp.suffix}"
                        n += 1
                    tmp = out.with_name("." + out.name + ".part")
                    shutil.copyfile(srcp, tmp)
                    os.replace(tmp, out)
                    _usb_job["bytes"] += t["size"]
                placed.append(dict(rows[t["id"]], path=str(out)))
                _usb_job["done"] += 1
            pl = dest / f"{_safe_name(chk['name'])}.m3u8"
            _write(pl, m3u8_text(chk["name"], placed, relative_to=dest).encode("utf-8"))
            from . import db as _db
            with _db.session() as c2:
                _record(c2, "usb", source, chk["name"], pl, len(placed), {"volume": volume}, None)
            _usb_job["playlist"] = str(pl)
        except Exception as ex:  # reported to the UI
            _usb_job["error"] = str(ex)
        finally:
            _usb_job["busy"] = False

    threading.Thread(target=run, name="usb-copy", daemon=True).start()
    return usb_status()
