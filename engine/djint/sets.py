"""Set Architect (Phase 5): briefs, presets, narrative stages, target curves and slots.

A set has
* a **brief**: what the set should be (duration, styles, BPM, energy, emotional direction, ...);
* **stages**: the narrative chapters (intro, development, build, peak, release, ... resolution) with
  relative lengths. They are part of the brief and fully editable; presets only give a starting point;
* **target curves** for energy, drive, emotional intensity and BPM, generated from the stages, or
  drawn by hand (a hand-drawn curve replaces the generated one until it is reset);
* **slots**: the ordered positions. A slot only ever holds a track you put there.

Positions on the timeline assume an even share of the set per track (duration / track count),
because how long each track plays is a DJ decision; the UI says so.
"""
from __future__ import annotations

import copy
import json
import sqlite3

import numpy as np

from .mood import AXIS_LABELS

# ------------------------------------------------------------------- stages ---
# Each stage kind gives start/end levels as a fraction between the brief's floor (0) and its peak
# intensity (1), for energy (e), drive (d) and emotional intensity (i). Peaks scale with their level.
STAGE_KINDS = {
    "intro":       {"label": "Introduction", "goal": "Establish the musical identity and atmosphere.",
                    "e": (0.10, 0.25), "d": (0.20, 0.35), "i": (0.15, 0.25)},
    "development": {"label": "Development", "goal": "Introduce groove, rhythm and forward movement.",
                    "e": (0.30, 0.45), "d": (0.40, 0.55), "i": (0.25, 0.40)},
    "build":       {"label": "Build", "goal": "Increase tension, drive and complexity.",
                    "e": (0.50, 0.80), "d": (0.55, 0.85), "i": (0.45, 0.75)},
    "peak":        {"label": "Peak", "goal": "Create a major emotional or physical impact.",
                    "e": (1.00, 1.00), "d": (1.00, 1.00), "i": (1.00, 1.00)},
    "release":     {"label": "Release", "goal": "Create breathing space and contrast before the next rise.",
                    "e": (0.45, 0.40), "d": (0.55, 0.50), "i": (0.55, 0.50)},
    "plateau":     {"label": "Sustain", "goal": "Hold a steady, hypnotic level and let the groove work.",
                    "e": (0.65, 0.65), "d": (0.85, 0.85), "i": (0.55, 0.55)},
    "resolution":  {"label": "Resolution", "goal": "Release tension and close the experience.",
                    "e": (0.70, 0.30), "d": (0.70, 0.35), "i": (0.75, 0.45)},
}
BREAKDOWN_DEPTH = {"none": 0.0, "few": 0.10, "some": 0.20, "many": 0.30}  # deepens releases
EXPECTED_VALLEYS = {"none": 0, "few": 1, "some": 2, "many": 4}
DRIVE_PROFILES = {
    "follows": "Follows the energy curve",
    "steady": "Steady and high throughout",
    "rising": "Keeps rising to the end",
    "relentless": "Relentless: high from early on",
}
DIRECTIONS = {
    "stay": "Keep one emotional colour",
    "darker": "Get darker over time",
    "brighter": "Get brighter and more uplifting",
    "deeper": "Grow deeper and more emotional",
    "harder": "Grow harder and more aggressive",
}
VOCALS = {
    "instrumental": "Instrumental only",
    "few": "Mostly instrumental, some vocals",
    "any": "Any",
    "vocal": "Vocal-led",
}


def stages_for(structure: str, n_peaks: int) -> list[dict]:
    """The default stage list for a structure; every stage is editable afterwards."""
    S = lambda kind, length, level=1.0, label=None: {  # noqa: E731
        "kind": kind, "length": length, "level": level, "label": label or STAGE_KINDS[kind]["label"]}
    if structure == "rolling":
        return [S("intro", 1), S("development", 2), S("plateau", 4, label="Rolling"), S("build", 1.5),
                S("peak", 1.5, 0.9), S("resolution", 1)]
    if structure == "hypnotic":
        return [S("intro", 1.5), S("plateau", 6, label="Hypnotic sustain"), S("resolution", 1)]
    if structure == "warmup":
        return [S("intro", 2), S("development", 3), S("build", 2, label="Hand-over build")]
    if structure == "closing":
        return [S("peak", 1.5, 0.9, "Opening peak"), S("release", 1), S("build", 1.5), S("peak", 2, 1.0, "Last peak"),
                S("resolution", 2.5, label="Long resolution")]
    # journey: 1, 2 or 3 peaks
    n_peaks = max(1, min(3, int(n_peaks)))
    if n_peaks == 1:
        return [S("intro", 1), S("development", 1.5), S("build", 2), S("peak", 2, 1.0, "Main peak"), S("resolution", 1.5)]
    out = [S("intro", 1), S("development", 1.5), S("build", 1.5), S("peak", 1, 0.85, "First peak"), S("release", 0.75)]
    if n_peaks == 3:
        out += [S("build", 1, label="Second build"), S("peak", 1, 0.9, "Second peak"), S("release", 0.75)]
    out += [S("build", 1.25, label="Final build" if n_peaks == 3 else "Second build"),
            S("peak", 1.5, 1.0, "Main peak"), S("resolution", 1.25)]
    return out


# ------------------------------------------------------------------ presets ---
def _brief(**kw) -> dict:
    b = {
        "duration_min": 120, "target_tracks": 22, "styles": [], "styles_strict": False,
        "bpm_range": [122, 132], "bpm_start": 124, "bpm_end": 130,
        "energy_start": 4.0, "peak_intensity": 9.0, "energy_end": 5.0,
        "drive_profile": "follows", "direction": "stay", "atmosphere": [], "avoid": [],
        "vocals": "few", "structure": "journey", "n_peaks": 2, "breakdowns": "few", "narrative": "",
    }
    b.update(kw)
    b["stages"] = kw.get("stages") or stages_for(b["structure"], b["n_peaks"])
    return b


PRESETS: dict[str, dict] = {
    "dark_hypnotic": {"label": "Dark & Hypnotic", "brief": _brief(
        styles=["Techno", "Minimal Techno", "Dub Techno"], bpm_range=[126, 136], bpm_start=128, bpm_end=133,
        energy_start=4, peak_intensity=8.5, energy_end=5, drive_profile="steady", direction="darker",
        atmosphere=["darkness", "hypnotic", "mystery"], avoid=["euphoria", "playfulness"], vocals="instrumental",
        structure="rolling", breakdowns="few")},
    "deep_emotional": {"label": "Deep & Emotional", "brief": _brief(
        styles=["Deep House", "Progressive House", "Melodic House"], bpm_range=[118, 126], bpm_start=120, bpm_end=124,
        energy_start=3, peak_intensity=7.5, energy_end=4, direction="deeper",
        atmosphere=["emotional_depth", "melancholy", "warmth"], avoid=["aggression"], vocals="few",
        structure="journey", n_peaks=2, breakdowns="some")},
    "energetic_driving": {"label": "Energetic & Driving", "brief": _brief(
        styles=["Techno", "Tech House"], bpm_range=[128, 138], bpm_start=130, bpm_end=136,
        energy_start=6, peak_intensity=9.5, energy_end=7, drive_profile="relentless", direction="harder",
        atmosphere=["tension", "aggression"], vocals="few", structure="journey", n_peaks=2, breakdowns="few")},
    "progressive_journey": {"label": "Progressive Journey", "brief": _brief(
        styles=["Progressive House", "Melodic House", "Tech House"], bpm_range=[120, 128], bpm_start=121, bpm_end=126,
        energy_start=3, peak_intensity=8.5, energy_end=4, drive_profile="rising", direction="deeper",
        atmosphere=["emotional_depth", "cinematic", "hypnotic"], vocals="few", structure="journey", n_peaks=3,
        breakdowns="some", duration_min=180, target_tracks=30)},
    "peak_time_techno": {"label": "Peak-Time Techno", "brief": _brief(
        styles=["Techno", "Hard Techno", "Acid"], bpm_range=[130, 145], bpm_start=132, bpm_end=140,
        energy_start=7, peak_intensity=10, energy_end=8, drive_profile="relentless", direction="harder",
        atmosphere=["aggression", "tension", "darkness"], avoid=["warmth", "playfulness"], vocals="instrumental",
        structure="journey", n_peaks=3, breakdowns="few", duration_min=90, target_tracks=18)},
    "underground_groovy": {"label": "Underground Groovy", "brief": _brief(
        styles=["Tech House", "Minimal", "Deep House", "Minimal Techno"], bpm_range=[124, 130], bpm_start=125, bpm_end=128,
        energy_start=4.5, peak_intensity=8, energy_end=5.5, drive_profile="steady", direction="stay",
        atmosphere=["sensuality", "playfulness", "hypnotic"], vocals="few", structure="rolling", breakdowns="few")},
    "melodic_cinematic": {"label": "Melodic & Cinematic", "brief": _brief(
        styles=["Melodic House", "Progressive House", "Trance", "Tech Trance"], bpm_range=[120, 130], bpm_start=122, bpm_end=128,
        energy_start=3.5, peak_intensity=9, energy_end=4, direction="deeper",
        atmosphere=["cinematic", "emotional_depth", "euphoria"], vocals="few", structure="journey", n_peaks=2,
        breakdowns="some")},
    "warm_up": {"label": "Warm-Up", "brief": _brief(
        styles=["Deep House", "Minimal", "Downtempo", "House"], bpm_range=[115, 126], bpm_start=116, bpm_end=124,
        energy_start=2.5, peak_intensity=6.5, energy_end=6.5, drive_profile="rising", direction="stay",
        atmosphere=["warmth", "hypnotic", "sensuality"], avoid=["aggression"], vocals="few", structure="warmup",
        n_peaks=1, breakdowns="none", duration_min=90, target_tracks=16)},
    "closing": {"label": "Closing Set", "brief": _brief(
        styles=[], bpm_range=[118, 132], bpm_start=128, bpm_end=120,
        energy_start=8, peak_intensity=9, energy_end=3, direction="deeper",
        atmosphere=["emotional_depth", "euphoria", "cinematic"], vocals="any", structure="closing",
        breakdowns="some", duration_min=90, target_tracks=16)},
}
STRUCTURES = {"journey": "Narrative journey (1–3 peaks)", "rolling": "Rolling journey", "hypnotic": "Sustained hypnotic",
              "warmup": "Warm-up (hand over rising)", "closing": "Closing (peak, then resolve)"}


def options() -> dict:
    return {"presets": [{"id": k, "label": v["label"], "brief": v["brief"]} for k, v in PRESETS.items()],
            "stage_kinds": {k: {"label": v["label"], "goal": v["goal"]} for k, v in STAGE_KINDS.items()},
            "structures": STRUCTURES, "drive_profiles": DRIVE_PROFILES, "directions": DIRECTIONS, "vocals": VOCALS,
            "breakdowns": list(BREAKDOWN_DEPTH), "axes": AXIS_LABELS}


def validate_brief(b: dict) -> dict:
    """Fill defaults and check ranges; raises ValueError with a readable message."""
    out = _brief(**{k: v for k, v in b.items() if k != "stages"}, stages=b.get("stages"))
    if not 10 <= float(out["duration_min"]) <= 720:
        raise ValueError("duration must be 10-720 minutes")
    if not 2 <= int(out["target_tracks"]) <= 200:
        raise ValueError("number of tracks must be 2-200")
    lo, hi = out["bpm_range"]
    if not (60 <= lo <= hi <= 200):
        raise ValueError("BPM range must be within 60-200 and low <= high")
    for k in ("energy_start", "peak_intensity", "energy_end"):
        if not 1 <= float(out[k]) <= 10:
            raise ValueError(f"{k} must be 1-10")
    for k, allowed in (("drive_profile", DRIVE_PROFILES), ("direction", DIRECTIONS), ("vocals", VOCALS),
                       ("breakdowns", BREAKDOWN_DEPTH), ("structure", STRUCTURES)):
        if out[k] not in allowed:
            raise ValueError(f"{k} must be one of {', '.join(allowed)}")
    for k in ("atmosphere", "avoid"):
        bad = [a for a in out[k] if a not in AXIS_LABELS]
        if bad:
            raise ValueError(f"unknown mood axis: {bad[0]}")
    if not out["stages"]:
        raise ValueError("a set needs at least one stage")
    for s in out["stages"]:
        if s.get("kind") not in STAGE_KINDS:
            raise ValueError(f"unknown stage kind: {s.get('kind')}")
        s["length"] = max(0.1, float(s.get("length", 1)))
        s["level"] = min(1.0, max(0.3, float(s.get("level", 1.0))))
        s["label"] = str(s.get("label") or STAGE_KINDS[s["kind"]]["label"])[:40]
    return out


# ------------------------------------------------------------------- curves ---
def stage_spans(brief: dict) -> list[dict]:
    total = sum(s["length"] for s in brief["stages"])
    t, out = 0.0, []
    for s in brief["stages"]:
        t1 = t + s["length"] / total
        out.append({**s, "t0": round(t, 4), "t1": round(t1, 4), "goal": STAGE_KINDS[s["kind"]]["goal"]})
        t = t1
    return out


def generated_curves(brief: dict) -> dict[str, list[list[float]]]:
    """Target curves from the stages, 1-10 (BPM in BPM). A floor drifts from energy_start to
    energy_end across the set; each stage sits at a fraction between that floor and the peak
    intensity. The energy curve starts at energy_start when the set opens with an intro and ends at
    energy_end when it closes with a resolution, build or sustain."""
    P, E0, E1 = float(brief["peak_intensity"]), float(brief["energy_start"]), float(brief["energy_end"])
    spans = stage_spans(brief)
    depth = BREAKDOWN_DEPTH[brief["breakdowns"]]
    # the highest peak reaches the brief's peak intensity; other peaks keep their relative level
    top = max((sp["level"] for sp in spans if sp["kind"] == "peak"), default=1.0)
    curves: dict[str, list[list[float]]] = {}
    for which, name in (("e", "energy"), ("d", "drive"), ("i", "intensity")):
        pts = []
        for s in spans:
            a, b = STAGE_KINDS[s["kind"]][which]
            if s["kind"] == "peak":
                a = b = s["level"] / top
            elif s["kind"] == "release":
                a, b = a - depth, b - depth
            for t, frac in ((s["t0"], a), (s["t1"], b)):
                floor = min(E0 + (E1 - E0) * t, P - 1.0)
                pts.append([t, floor + frac * (P - floor)])
        if name == "energy":
            if spans[0]["kind"] == "intro":
                pts[0][1] = E0
            if spans[-1]["kind"] in ("resolution", "build", "plateau"):
                pts[-1][1] = E1
        curves[name] = [[round(t, 4), round(float(np.clip(v, 1, 10)), 2)] for t, v in pts]
    # drive profile
    dp = brief["drive_profile"]
    if dp != "follows":
        pts = curves["drive"]
        for p in pts:
            t, v = p
            if dp == "steady":
                p[1] = round(max(v, P - 1.5) if t > 0.1 else v, 2)
            elif dp == "rising":
                p[1] = round(max(v, brief["energy_start"] + (P - brief["energy_start"]) * t), 2)
            elif dp == "relentless":
                p[1] = round(max(v, P - 1.0) if t > 0.15 else max(v, P - 2.5), 2)
    curves["bpm"] = [[0.0, float(brief["bpm_start"])], [1.0, float(brief["bpm_end"])]]
    return curves


def at(points: list[list[float]], t: float) -> float | None:
    if not points:
        return None
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    return float(np.interp(t, xs, ys))


def stage_at(spans: list[dict], t: float) -> dict:
    for s in spans:
        if s["t0"] <= t < s["t1"]:
            return s
    return spans[-1]


def mood_targets(brief: dict, t: float) -> dict[str, float]:
    """Emotional direction as gentle targets that shift over the set (1-10). Only the axes the
    direction names are targeted; the rest are left to the atmosphere preference."""
    d = brief["direction"]
    shift = {"darker": {"darkness": (5, 8.5), "brightness": (5, 2.5)},
             "brighter": {"brightness": (4, 8), "euphoria": (4, 8)},
             "deeper": {"emotional_depth": (4.5, 8.5), "melancholy": (4, 6.5)},
             "harder": {"aggression": (4, 8.5), "tension": (4.5, 8.5)}}.get(d, {})
    return {ax: a + (b - a) * t for ax, (a, b) in shift.items()}


# --------------------------------------------------------------- storage ---
def _row(conn: sqlite3.Connection, set_id: int) -> sqlite3.Row:
    r = conn.execute("SELECT * FROM sets WHERE id=?", (set_id,)).fetchone()
    if not r:
        raise KeyError(set_id)
    return r


def list_sets(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute("""SELECT s.id, s.name, s.preset, s.brief_json, s.updated_at,
                                  (SELECT COUNT(*) FROM set_slots WHERE set_id=s.id AND track_id IS NOT NULL) AS filled,
                                  (SELECT COUNT(*) FROM set_slots WHERE set_id=s.id) AS slots
                           FROM sets s ORDER BY s.updated_at DESC""").fetchall()
    out = []
    for r in rows:
        b = json.loads(r["brief_json"])
        out.append({"id": r["id"], "name": r["name"], "preset": r["preset"], "updated_at": r["updated_at"],
                    "filled": r["filled"], "slots": r["slots"], "duration_min": b["duration_min"]})
    return out


def create(conn: sqlite3.Connection, name: str, preset: str | None = None, brief: dict | None = None) -> int:
    name = (name or "").strip()[:80] or "Untitled set"
    if preset and preset not in PRESETS:
        raise ValueError(f"unknown preset {preset}")
    b = validate_brief(brief if brief is not None else copy.deepcopy(PRESETS[preset]["brief"]) if preset else _brief())
    cur = conn.execute("INSERT INTO sets(name, preset, brief_json) VALUES (?, ?, ?)", (name, preset, json.dumps(b)))
    sid = cur.lastrowid
    conn.executemany("INSERT INTO set_slots(set_id, idx) VALUES (?, ?)", [(sid, i) for i in range(int(b["target_tracks"]))])
    return sid


def update(conn: sqlite3.Connection, set_id: int, name: str | None = None, brief: dict | None = None,
           curves: dict | None = None, reset_curves: list[str] | None = None) -> None:
    r = _row(conn, set_id)
    if name is not None:
        conn.execute("UPDATE sets SET name=? WHERE id=?", ((name.strip() or "Untitled set")[:80], set_id))
    if brief is not None:
        b = validate_brief(brief)
        conn.execute("UPDATE sets SET brief_json=? WHERE id=?", (json.dumps(b), set_id))
        # grow the slot list to the new track count; never drop placed tracks
        n = conn.execute("SELECT COUNT(*) FROM set_slots WHERE set_id=?", (set_id,)).fetchone()[0]
        target = int(b["target_tracks"])
        if target > n:
            conn.executemany("INSERT INTO set_slots(set_id, idx) VALUES (?, ?)", [(set_id, i) for i in range(n, target)])
        elif target < n:
            last_filled = conn.execute("SELECT MAX(idx) FROM set_slots WHERE set_id=? AND track_id IS NOT NULL",
                                       (set_id,)).fetchone()[0]
            keep = max(target, (last_filled + 1) if last_filled is not None else 0)
            conn.execute("DELETE FROM set_slots WHERE set_id=? AND idx>=?", (set_id, keep))
    if curves is not None or reset_curves:
        cur = json.loads(r["curves_json"] or "{}")
        for k, pts in (curves or {}).items():
            if k not in ("energy", "drive", "intensity", "bpm"):
                raise ValueError(f"unknown curve {k}")
            lo, hi = (60, 200) if k == "bpm" else (1, 10)
            clean = sorted(([min(1.0, max(0.0, float(t))), min(hi, max(lo, float(v)))] for t, v in pts), key=lambda p: p[0])  # stable: keeps steps
            if len(clean) < 2:
                raise ValueError("a curve needs at least two points")
            cur[k] = clean
        for k in reset_curves or []:
            cur.pop(k, None)
        conn.execute("UPDATE sets SET curves_json=? WHERE id=?", (json.dumps(cur) if cur else None, set_id))
    conn.execute("UPDATE sets SET updated_at=datetime('now') WHERE id=?", (set_id,))


def delete(conn: sqlite3.Connection, set_id: int) -> None:
    _row(conn, set_id)
    conn.execute("DELETE FROM sets WHERE id=?", (set_id,))


def set_slots(conn: sqlite3.Connection, set_id: int, track_ids: list[int | None]) -> None:
    """Replace the slot order (drag-and-drop sends the whole list). A track may appear only once."""
    _row(conn, set_id)
    seen = set()
    for t in track_ids:
        if t is None:
            continue
        if t in seen:
            raise ValueError("a track can only be in a set once")
        seen.add(t)
    if seen:
        ok = {r[0] for r in conn.execute(f"SELECT id FROM tracks WHERE id IN ({','.join('?' * len(seen))})", list(seen))}
        if ok != seen:
            raise ValueError("unknown track")
    locks = {r["idx"]: (r["locked"], r["note"]) for r in conn.execute("SELECT idx, locked, note FROM set_slots WHERE set_id=?", (set_id,))}
    conn.execute("DELETE FROM set_slots WHERE set_id=?", (set_id,))
    conn.executemany("INSERT INTO set_slots(set_id, idx, track_id, locked, note) VALUES (?, ?, ?, ?, ?)",
                     [(set_id, i, t, *(locks.get(i, (0, None)))) for i, t in enumerate(track_ids)])
    conn.execute("UPDATE sets SET updated_at=datetime('now') WHERE id=?", (set_id,))


def load(conn: sqlite3.Connection, set_id: int) -> dict:
    r = _row(conn, set_id)
    brief = validate_brief(json.loads(r["brief_json"]))
    custom = json.loads(r["curves_json"] or "{}")
    gen = generated_curves(brief)
    curves = {k: custom.get(k, gen[k]) for k in gen}
    slots = [dict(x) for x in conn.execute("SELECT idx, track_id, locked, note FROM set_slots WHERE set_id=? ORDER BY idx", (set_id,))]
    return {"id": r["id"], "name": r["name"], "preset": r["preset"], "brief": brief, "curves": curves,
            "generated": gen, "custom": sorted(custom), "spans": stage_spans(brief), "slots": slots,
            "updated_at": r["updated_at"]}


def slot_time(n: int, i: int) -> float:
    """Centre of slot i on the 0-1 timeline."""
    return (i + 0.5) / max(n, 1)


def targets(s: dict, i: int) -> dict:
    n = len(s["slots"])
    t = slot_time(n, i)
    st = stage_at(s["spans"], t)
    return {"t": t, "energy": at(s["curves"]["energy"], t), "drive": at(s["curves"]["drive"], t),
            "intensity": at(s["curves"]["intensity"], t), "bpm": at(s["curves"]["bpm"], t),
            "stage": {"kind": st["kind"], "label": st["label"], "goal": st["goal"]},
            "moods": mood_targets(s["brief"], t),
            "minute": round(s["brief"]["duration_min"] * i / max(n, 1), 1)}
