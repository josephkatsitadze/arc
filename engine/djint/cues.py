"""Hot cues (pads A-H): placed by you in Track DNA, or automatically from the structure analysis.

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
    """Nearest beat (or downbeat) to t. Before the grid's first beat or after its last one (Rekordbox's grid
    often starts at the first kick, after a beatless intro), the grid is continued at its own spacing."""
    beats, down = gr["beats"], gr["down"]
    if mode == "off" or beats.size == 0:
        return t
    cand = beats[down] if mode == "bar" and down.any() else beats
    if cand.size >= 2:
        step = float(np.median(np.diff(cand)))
        if t < cand[0] - step / 2:
            return float(cand[0] - round((cand[0] - t) / step) * step)
        if t > cand[-1] + step / 2:
            return float(cand[-1] + round((t - cand[-1]) / step) * step)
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
    hot = [dict(r) for r in conn.execute("SELECT num, start, name, color, grid, auto, note, updated_at FROM hot_cues "
                                         "WHERE track_id=? ORDER BY num", (tid,))]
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
    old = conn.execute("SELECT start, name, color, grid, note FROM hot_cues WHERE track_id=? AND num=?", (tid, num)).fetchone()
    nm = (name if name is not None else (old["name"] if old else None))
    nm = (nm or "").strip()[:40] or None
    col = _color(color) if color is not None else (old["color"] if old else COLORS["green"])
    src = "off" if snap_mode == "off" else gr["source"]
    if old is not None and snap_mode == "off" and abs(old["start"] - t) < 1e-6:
        src = old["grid"]                 # renamed or recoloured only: keep what it was snapped to
    # any edit makes the cue yours (auto=0); the reason it was placed is kept while it stays where it was
    note = old["note"] if old is not None and abs(old["start"] - t) < 1e-6 else None
    conn.execute("INSERT INTO hot_cues(track_id, num, start, name, color, grid, auto, note) VALUES (?,?,?,?,?,?,0,?) "
                 "ON CONFLICT(track_id, num) DO UPDATE SET start=excluded.start, name=excluded.name, color=excluded.color, "
                 "grid=excluded.grid, auto=0, note=excluded.note, updated_at=datetime('now','localtime')",
                 (tid, num, t, nm, col, src, note))
    return state(conn, tid)


def delete_cue(conn: sqlite3.Connection, tid: int, num: int) -> dict:
    conn.execute("DELETE FROM hot_cues WHERE track_id=? AND num=?", (tid, num))
    return state(conn, tid)


def rb_hot(conn: sqlite3.Connection, tid: int) -> list[dict]:
    """The track's hot cues (and hot loops) in the Rekordbox import: they count as your own cues."""
    return [dict(r) for r in conn.execute(
        "SELECT q.num, q.start, q.end, q.name, q.kind FROM rb_cues q JOIN rb_tracks r ON r.rb_id=q.rb_id "
        "WHERE r.track_id=? AND q.kind IN ('hot','hot_loop') AND q.num BETWEEN 0 AND 7 "
        "AND r.rb_id=(SELECT rb_id FROM rb_tracks WHERE track_id=? LIMIT 1) ORDER BY q.num", (tid, tid))]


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


# ------------------------------------------------------------------ automatic cues ---
# What each kind of point is called, its colour, and how much it matters when pads are short
# (lower = placed first). Built from the sections Track DNA labels and the mix points it finds.
AUTO_KINDS = {
    "intro":     ("Intro",     "green",  0),
    "drop":      ("Drop",      "red",    1),
    "breakdown": ("Breakdown", "blue",   2),
    "mix_out":   ("Mix out",   "pink",   3),
    "kick_in":   ("Kick in",   "aqua",   4),
    "outro":     ("Outro",     "purple", 5),
    "build":     ("Build-up",  "yellow", 6),
    "peak":      ("Peak",      "orange", 7),
}
AUTO_MODES = ("fill", "redo")
LOW_DOWNBEAT = 0.03       # downbeat confidence of the least certain ~20% of a 1,050-track library
# Checked against 770 hot and memory cues a DJ placed by hand in Rekordbox (150 tracks): cues within
# 0.15 s of one of theirs went from 11% to 47% (drops), 9% to 29% (breakdowns), 18% to 38% (kick in)
# and 20% to 46% (intro) with this refinement on. Their cues are not all at section starts, so 100% is not the aim.
REFINE = True
MIN_GAP_BARS = 2          # two points closer than this become one cue (the more important one)


def audio_edge(bars: dict | None, gr: dict, t: float, kind: str) -> float | None:
    """Move a section start to the bar line where the low end actually steps up (drop, kick in) or down
    (breakdown), using the low-band waveform kept from the analysis.

    Our section starts sit on our own bar lines, which can be a beat or two off the music's bar 1.
    Candidates: the grid's downbeats within one bar of t when it has reliable ones (Rekordbox's),
    else every beat within one bar. Score: low-band level over the bar after the candidate minus the bar
    before it. None when there is no waveform or grid to work with."""
    if bars is None or "wave" not in bars or gr["beats"].size < 8:
        return None
    low, fps = np.asarray(bars["wave"][0], float), float(bars["wave_fps"])
    beats = gr["beats"]
    step = float(np.median(np.diff(beats)))
    bar = 4 * step
    pool = beats[gr["down"]] if gr["source"] == "rekordbox" and gr["down"].any() else beats
    cand = pool[np.abs(pool - t) <= bar + step / 2]
    if cand.size == 0:
        return None

    def level(a: float, b: float) -> float:
        i, j = max(0, int(a * fps)), min(len(low), int(b * fps))
        return float(low[i:j].mean()) if j > i else 0.0
    sign = -1.0 if kind == "breakdown" else 1.0
    score = [sign * (level(c, c + bar) - level(c - bar, c)) for c in cand]
    return float(cand[int(np.argmax(score))])


def auto_plan(conn: sqlite3.Connection, tid: int) -> dict:
    """Where automatic cues would go, most important first. Reads the analysis only; writes nothing."""
    segs = [dict(r) for r in conn.execute("SELECT idx, start, start_bar, bars, label, energy, kick FROM track_segments "
                                          "WHERE track_id=? ORDER BY idx", (tid,))]
    if not segs:
        raise ValueError("this track has not been analysed yet: run the analysis first")
    a = conn.execute("SELECT downbeat_confidence FROM track_analysis WHERE track_id=?", (tid,)).fetchone()
    mix = [dict(r) for r in conn.execute("SELECT kind, time, bar, note FROM track_cues WHERE track_id=? ORDER BY time", (tid,))]
    # length of one bar, from the sections themselves (each one starts on a bar)
    bar_s = float(np.median([(b["start"] - s["start"]) / max(s["bars"], 1) for s, b in zip(segs, segs[1:])])) \
        if len(segs) > 1 else 2.0

    cand: list[dict] = []

    def add(kind: str, t: float, why: str, n: int | None = None):
        name, color, prio = AUTO_KINDS[kind]
        cand.append({"kind": kind, "start": float(t), "name": f"{name} {n}" if n else name, "color": COLORS[color],
                     "priority": prio, "note": why})

    first = segs[0]
    add("intro", first["start"], f"first bar{' of a ' + str(first['bars']) + '-bar intro' if first['label'] == 'intro' else ''}")
    drops = [s for s in segs[1:] if s["label"] == "drop"]
    for i, sg in enumerate(segs[1:], 1):
        prev = segs[i - 1]
        lab = sg["label"]
        if lab == "drop":
            n = drops.index(sg) + 1 if len(drops) > 1 else None
            add("drop", sg["start"], f"kick back after the {prev['label']} ({prev['bars']} bars); energy "
                f"{prev['energy']:.1f} → {sg['energy']:.1f}", n)
        elif lab == "breakdown":
            add("breakdown", sg["start"], f"kick drops out for {sg['bars']} bars (kick in {sg['kick']:.0%} of bars)")
        elif lab == "build":
            add("build", sg["start"], f"{sg['bars']} bars rising into the next section")
        elif lab == "outro":
            add("outro", sg["start"], f"last {sg['bars']} bars; energy {sg['energy']:.1f}")
        elif lab == "peak" and not drops:
            add("peak", sg["start"], f"highest-energy section ({sg['energy']:.1f}), {sg['bars']} bars")
    ins = [m for m in mix if m["kind"] == "mix_in" and m["bar"]]
    if ins:
        add("kick_in", ins[0]["time"], ins[0]["note"])
    outs = [m for m in mix if m["kind"] == "mix_out"]
    if outs:
        add("mix_out", outs[0]["time"], outs[0]["note"])

    # drops, kick-ins and breakdowns go on the bar line where the low end really changes
    if REFINE:
        from .dna import load_bars
        bars, gr = load_bars(tid), grid(conn, tid)
        for c in cand:
            if c["kind"] in ("drop", "kick_in", "breakdown"):
                e = audio_edge(bars, gr, c["start"], c["kind"])
                if e is not None and abs(e - c["start"]) > 0.05:
                    c["start"] = e
                    c["note"] += "; placed on the bar where the low end " + ("drops out" if c["kind"] == "breakdown" else "comes in")
            elif c["kind"] == "intro" and gr["source"] == "rekordbox" and gr["down"].any():
                d = gr["beats"][gr["down"]]
                d = d[d >= -0.01]
                if d.size and d[0] < first["start"] + first["bars"] * bar_s:
                    c["start"] = float(d[0])
                    c["note"] += "; on the first downbeat of Rekordbox's grid"

    # merge points that land on (nearly) the same bar: keep the more important one
    kept: list[dict] = []
    for c in sorted(cand, key=lambda c: (c["priority"], c["start"])):
        if all(abs(c["start"] - k["start"]) >= MIN_GAP_BARS * bar_s - 1e-6 for k in kept):
            kept.append(c)
    warn = []
    dconf = float(a["downbeat_confidence"] or 0) if a else 0.0
    if dconf < LOW_DOWNBEAT:
        warn.append(f"Where the bars start is uncertain for this track (downbeat confidence {dconf:.2f}, among the "
                    "least certain fifth of tracks): check that the cues land on the first beat of a phrase.")
    if len(segs) < 3:
        warn.append("Few sections were found, so there are only a few cues.")
    return {"cues": kept, "warnings": warn, "downbeat_confidence": round(dconf, 2), "method": "structure analysis (heuristic)"}


def auto_place(conn: sqlite3.Connection, tid: int, mode: str = "fill") -> dict:
    """Put the automatic cues on pads. fill: only empty pads. redo: also replace earlier automatic cues.
    Cues you placed or edited yourself are never moved or removed."""
    if mode not in AUTO_MODES:
        raise ValueError("mode must be fill or redo")
    plan = auto_plan(conn, tid)
    if mode == "redo":
        conn.execute("DELETE FROM hot_cues WHERE track_id=? AND auto=1", (tid,))
    have = [dict(r) for r in conn.execute("SELECT num, start FROM hot_cues WHERE track_id=?", (tid,))]
    # pads you use in Rekordbox stay yours: the export keeps those cues, so automatic ones never take their place
    rb = rb_hot(conn, tid)
    have += [{"num": q["num"], "start": q["start"]} for q in rb]
    free = [n for n in range(8) if n not in {h["num"] for h in have}]
    gr = grid(conn, tid)
    dur = _duration(conn, tid)
    todo = []
    for c in plan["cues"]:                               # most important first
        if len(todo) == len(free):
            break
        t = min(max(0.0, snap(gr, c["start"], "beat")), max(0.0, dur - 0.01))
        if any(abs(t - h["start"]) < 0.05 for h in have):  # you already have a cue there
            continue
        todo.append({**c, "start": t})
    todo.sort(key=lambda c: c["start"])                  # pads read left to right through the track
    for num, c in zip(free, todo):
        conn.execute("INSERT INTO hot_cues(track_id, num, start, name, color, grid, auto, note) VALUES (?,?,?,?,?,?,1,?)",
                     (tid, num, c["start"], c["name"], c["color"], gr["source"], c["note"]))
    out = state(conn, tid)
    warnings = list(plan["warnings"])
    if rb:
        warnings.append(f"Pads {', '.join(PADS[q['num']] for q in rb)} hold your Rekordbox cues, so they were left free; "
                        "the Rekordbox export keeps those cues.")
    out.update(placed=len(todo), skipped=len(plan["cues"]) - len(todo), warnings=warnings,
               method=plan["method"], rekordbox_pads=[q["num"] for q in rb])
    return out


def auto_bulk(conn: sqlite3.Connection, ids: list[int] | None = None, mode: str = "fill",
              only_without_cues: bool = True) -> dict:
    """Automatic cues for many tracks (all analysed tracks when ids is None)."""
    if ids is None:
        ids = [r[0] for r in conn.execute("SELECT DISTINCT track_id FROM track_segments ORDER BY track_id")]
    done = placed = had = not_analysed = 0
    for tid in ids:
        if only_without_cues and (conn.execute("SELECT 1 FROM hot_cues WHERE track_id=? AND auto=0 LIMIT 1", (tid,)).fetchone()
                                  or rb_hot(conn, tid)):       # your cues in ARC or in Rekordbox
            had += 1
            continue
        try:
            r = auto_place(conn, tid, mode)
        except ValueError:
            not_analysed += 1
            continue
        done += 1
        placed += r["placed"]
    return {"tracks": done, "cues": placed, "skipped_with_own_cues": had, "not_analysed": not_analysed}


def for_tracks(conn: sqlite3.Connection, ids: list[int]) -> dict[int, list[dict]]:
    if not ids:
        return {}
    qs = ",".join("?" * len(ids))
    out: dict[int, list[dict]] = {}
    for r in conn.execute(f"SELECT track_id, num, start, name, color, auto FROM hot_cues WHERE track_id IN ({qs}) ORDER BY num", ids):
        out.setdefault(r["track_id"], []).append(dict(r))
    return out
