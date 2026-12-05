"""Hot cues (pads A-H) that you place in Track DNA.

Cues snap to a beat grid. Rekordbox's grid is used when the Rekordbox import knows a constant-tempo
grid for the track, because that is the grid the players quantise to; otherwise our analysed grid.
Exported to Rekordbox XML as POSITION_MARK Num 0-7. Nothing is written to the music file.
"""
from __future__ import annotations

import re
import sqlite3

import numpy as np

PADS = "ABCDEFGH"
# Offered colours. Rekordbox and the players show the nearest colour of their own palette.
COLORS = {"green": "#28e214", "aqua": "#10b1e8", "blue": "#305aff", "purple": "#a040ff",
          "pink": "#f870f8", "red": "#e62828", "orange": "#ff8c00", "yellow": "#e6c814"}
SNAPS = ("beat", "bar", "off")


def _duration(conn: sqlite3.Connection, tid: int) -> float:
    r = conn.execute("SELECT COALESCE(a.duration, t.duration) FROM tracks t LEFT JOIN track_analysis a ON a.track_id=t.id "
                     "WHERE t.id=?", (tid,)).fetchone()
    if r is None:
        raise ValueError("track not found")
    return float(r[0] or 0)


def grid(conn: sqlite3.Connection, tid: int) -> dict:
    """Beat times and downbeat flags for snapping: Rekordbox's grid if known, else ours."""
    dur = _duration(conn, tid)
    full = conn.execute("SELECT r.grid_bpm, g.times, g.beats FROM rb_tracks r JOIN rb_grids g ON g.rb_id=r.rb_id "
                        "WHERE r.track_id=? LIMIT 1", (tid,)).fetchone()
    if full is not None:
        t = np.frombuffer(full["times"], "<f8")
        if t.size >= 4:
            bb = np.frombuffer(full["beats"], "u1")
            bpm = float(60.0 / np.median(np.diff(t)))
            return {"source": "rekordbox", "bpm": bpm, "beats": t.astype(float), "down": bb == 1}
    rb = conn.execute("SELECT grid_bpm, grid_downbeat, grid_variable FROM rb_tracks WHERE track_id=? AND grid_bpm > 0 "
                      "AND grid_downbeat IS NOT NULL LIMIT 1", (tid,)).fetchone()
    if rb is not None and not rb["grid_variable"]:
        beat = 60.0 / rb["grid_bpm"]
        k0 = -int(np.floor(rb["grid_downbeat"] / beat))
        k = np.arange(k0, int((dur - rb["grid_downbeat"]) / beat) + 1)
        t = rb["grid_downbeat"] + k * beat
        return {"source": "rekordbox", "bpm": float(rb["grid_bpm"]), "beats": t, "down": (k % 4) == 0}
    from .dna import load_bars
    b = load_bars(tid)
    if b is None or len(b.get("grid", [])) < 2:
        return {"source": "none", "bpm": None, "beats": np.array([]), "down": np.array([], bool)}
    g = np.asarray(b["grid"], float)
    bars = np.asarray(b.get("bar_t", []), float)
    down = np.zeros(len(g), bool)
    if bars.size:
        j = np.clip(np.searchsorted(g, bars), 0, len(g) - 1)
        j = np.where((j > 0) & (np.abs(g[j - 1] - bars) < np.abs(g[j] - bars)), j - 1, j)
        down[j] = True
    return {"source": "ours", "bpm": float(60.0 / np.median(np.diff(g))), "beats": g, "down": down}


def snap(gr: dict, t: float, mode: str) -> float:
    beats, down = gr["beats"], gr["down"]
    if mode == "off" or beats.size == 0:
        return t
    cand = beats[down] if mode == "bar" and down.any() else beats
    return float(cand[np.argmin(np.abs(cand - t))])


def _color(c: str | None) -> str | None:
    if c is None:
        return None
    c = COLORS.get(c, c).lower()
    if not re.fullmatch(r"#[0-9a-f]{6}", c):
        raise ValueError("colour must be one of the palette names or #rrggbb")
    return c


def state(conn: sqlite3.Connection, tid: int) -> dict:
    gr = grid(conn, tid)
    hot = [dict(r) for r in conn.execute("SELECT num, start, name, color, grid, updated_at FROM hot_cues WHERE track_id=? ORDER BY num", (tid,))]
    for h in hot:
        h["pad"] = PADS[h["num"]]
    rb = conn.execute("SELECT rb_id FROM rb_tracks WHERE track_id=? LIMIT 1", (tid,)).fetchone()
    rbc = [dict(r) for r in conn.execute("SELECT kind, num, start, end, name, color FROM rb_cues WHERE rb_id=? ORDER BY start",
                                         (rb["rb_id"],))] if rb else []
    return {"track_id": tid, "hot": hot, "rekordbox": rbc, "in_rekordbox": rb is not None,
            "grid": {"source": gr["source"], "bpm": gr["bpm"], "beats": np.round(gr["beats"], 4).tolist(),
                     "down": gr["down"].astype(int).tolist()},
            "palette": COLORS, "pads": PADS}


def set_cue(conn: sqlite3.Connection, tid: int, num: int, start: float, *, name: str | None = None,
            color: str | None = None, snap_mode: str = "beat") -> dict:
    if not 0 <= num <= 7:
        raise ValueError("pad must be 0-7 (A-H)")
    if snap_mode not in SNAPS:
        raise ValueError("snap must be beat, bar or off")
    dur = _duration(conn, tid)
    gr = grid(conn, tid)
    t = min(max(0.0, snap(gr, float(start), snap_mode)), max(0.0, dur - 0.01))
    old = conn.execute("SELECT start, name, color, grid FROM hot_cues WHERE track_id=? AND num=?", (tid, num)).fetchone()
    nm = (name if name is not None else (old["name"] if old else None))
    nm = (nm or "").strip()[:40] or None
    col = _color(color) if color is not None else (old["color"] if old else COLORS["green"])
    src = "off" if snap_mode == "off" else gr["source"]
    if old is not None and snap_mode == "off" and abs(old["start"] - t) < 1e-6:
        src = old["grid"]                 # renamed or recoloured only: keep what it was snapped to
    conn.execute("INSERT INTO hot_cues(track_id, num, start, name, color, grid) VALUES (?,?,?,?,?,?) "
                 "ON CONFLICT(track_id, num) DO UPDATE SET start=excluded.start, name=excluded.name, color=excluded.color, "
                 "grid=excluded.grid, updated_at=datetime('now','localtime')",
                 (tid, num, t, nm, col, src))
    return state(conn, tid)


def delete_cue(conn: sqlite3.Connection, tid: int, num: int) -> dict:
    conn.execute("DELETE FROM hot_cues WHERE track_id=? AND num=?", (tid, num))
    return state(conn, tid)


def from_rekordbox(conn: sqlite3.Connection, tid: int, replace: bool = False) -> dict:
    """Copy the hot cues from the Rekordbox import into the editor (loops come in as their start point)."""
    st = state(conn, tid)
    taken = {h["num"] for h in st["hot"]}
    if replace:
        conn.execute("DELETE FROM hot_cues WHERE track_id=?", (tid,))
        taken = set()
    n = 0
    for q in st["rekordbox"]:
        if q["kind"] not in ("hot", "hot_loop") or q["num"] is None or not 0 <= q["num"] <= 7 or q["num"] in taken:
            continue
        conn.execute("INSERT INTO hot_cues(track_id, num, start, name, color, grid) VALUES (?,?,?,?,?, 'rekordbox')",
                     (tid, q["num"], q["start"], q["name"], q["color"] or COLORS["green"]))
        taken.add(q["num"])
        n += 1
    out = state(conn, tid)
    out["copied"] = n
    return out


def for_tracks(conn: sqlite3.Connection, ids: list[int]) -> dict[int, list[dict]]:
    if not ids:
        return {}
    qs = ",".join("?" * len(ids))
    out: dict[int, list[dict]] = {}
    for r in conn.execute(f"SELECT track_id, num, start, name, color FROM hot_cues WHERE track_id IN ({qs}) ORDER BY num", ids):
        out.setdefault(r["track_id"], []).append(dict(r))
    return out
