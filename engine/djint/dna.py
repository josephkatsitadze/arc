"""Interpretation layer: turns raw measurements into Track DNA.

Scores are *relative to your library*: every measured feature is converted to a library
percentile, then combined with documented weights. Energy 7 means "more energetic in its main
section than ~2/3 of your library". Every score stores the components it was built from.

This runs over stored measurements only (no audio decoding) and takes seconds for the whole
library, so weights can be revised and everything re-scored instantly.
"""
from __future__ import annotations

import json
import logging
import sqlite3

import numpy as np

from . import config

log = logging.getLogger(__name__)
MODEL_VERSION = "energy-drive-2"
Q = np.linspace(0, 1, 101)

# weights are deliberately simple and visible; tune them here
# Loudness is measured *relative to the track's own integrated level*: DJs gain-match, so a quiet
# 1990s master must not read as low-energy. Energy comes from density, attack, brightness, kick, tempo.
BAR_ENERGY_W = {"rel_loud": 0.2, "onset_rate": 0.2, "flux": 0.2, "high_share": 0.1, "kick": 0.15, "bpm": 0.15}
DRIVE_W = {"kick_coverage": 0.25, "pulse_clarity": 0.2, "onset_rate": 0.15, "bass_fill": 0.15,
           "perc_ratio": 0.1, "bpm": 0.15}
BAR_DRIVE_W = {"kick": 0.4, "onset_rate": 0.25, "bass_fill": 0.2, "perc": 0.15}


def load_bars(track_id: int) -> dict | None:
    p = config.FEATURE_DIR / f"{track_id}.npz"
    if not p.exists():
        return None
    with np.load(p) as z:
        return {k: z[k] for k in z.files}


class Calib:
    def __init__(self, q: dict[str, list[float]]):
        self.q = {k: np.asarray(v) for k, v in q.items()}

    def pct(self, name: str, x):
        qs = self.q[name]
        return np.interp(x, qs, Q)


def _bar_energy_raw(c: Calib, b: dict, a) -> np.ndarray:
    parts = {
        "rel_loud": c.pct("bar_rel_loud", b["bar_loud"] - (a["lufs"] or -10.0)),
        "bpm": np.full(len(b["bar_loud"]), float(c.pct("track_bpm", a["bpm"] or 120.0))),
        "onset_rate": c.pct("bar_onset_rate", b["bar_onset_rate"]),
        "flux": c.pct("bar_flux", b["bar_flux"]),
        "high_share": c.pct("bar_high_share", b["bar_high_share"]),
        "kick": b["bar_kick"],
    }
    e = sum(BAR_ENERGY_W[k] * v for k, v in parts.items())
    return np.convolve(e, np.ones(2) / 2, mode="same")


def _bar_drive_raw(c: Calib, b: dict) -> np.ndarray:
    parts = {
        "kick": b["bar_kick"],
        "onset_rate": c.pct("bar_onset_rate", b["bar_onset_rate"]),
        "bass_fill": c.pct("bar_bass_fill", b["bar_bass_fill"]),
        "perc": c.pct("bar_perc", b["bar_perc"]),
    }
    d = sum(BAR_DRIVE_W[k] * v for k, v in parts.items())
    return np.convolve(d, np.ones(2) / 2, mode="same")


def _main_energy(e: np.ndarray) -> float:
    return float(np.percentile(e, 75))


def _drive_parts(c: Calib, a: sqlite3.Row) -> dict[str, float]:
    return {k: float(c.pct(f"track_{k}", a[k] if a[k] is not None else 0.0)) for k in DRIVE_W}


# ------------------------------------------------------------ calibration ---
def calibrate(conn: sqlite3.Connection) -> Calib | None:
    rows = conn.execute("SELECT * FROM track_analysis").fetchall()
    if not rows:
        return None
    acc: dict[str, list[np.ndarray]] = {}
    bars_by_id = {}
    for r in rows:
        b = load_bars(r["track_id"])
        if b is None:
            continue
        bars_by_id[r["track_id"]] = b
        for k in ("bar_onset_rate", "bar_flux", "bar_high_share", "bar_bass_fill", "bar_perc"):
            acc.setdefault(k, []).append(b[k])
        acc.setdefault("bar_rel_loud", []).append(b["bar_loud"] - (r["lufs"] or -10.0))
    q = {k: np.quantile(np.concatenate(v), Q).tolist() for k, v in acc.items()}
    for k in DRIVE_W:
        vals = np.array([r[k] if r[k] is not None else 0.0 for r in rows], dtype=float)
        q[f"track_{k}"] = np.quantile(vals, Q).tolist()
    for k in ("centroid_hz", "low_share", "high_share", "lra", "offbeat", "syncopation", "lufs"):
        vals = np.array([r[k] for r in rows if r[k] is not None], dtype=float)
        if len(vals):
            q[f"track_{k}"] = np.quantile(vals, Q).tolist()
    c = Calib(q)
    # second stage: distributions of track-level raw scores -> 1..10 spread over the library
    mains, drives = [], []
    for r in rows:
        b = bars_by_id.get(r["track_id"])
        if b is None:
            continue
        mains.append(_main_energy(_bar_energy_raw(c, b, r)))
        parts = _drive_parts(c, r)
        drives.append(sum(DRIVE_W[k] * v for k, v in parts.items()))
    q["track_energy_raw"] = np.quantile(mains, Q).tolist()
    q["track_drive_raw"] = np.quantile(drives, Q).tolist()
    q["_n_tracks"] = [float(len(mains))]
    conn.execute(
        "INSERT INTO calibration(name, data) VALUES ('library', ?) ON CONFLICT(name) DO UPDATE SET data=excluded.data, updated_at=datetime('now')",
        (json.dumps(q),),
    )
    return Calib(q)


def load_calibration(conn: sqlite3.Connection) -> Calib | None:
    r = conn.execute("SELECT data FROM calibration WHERE name='library'").fetchone()
    return Calib(json.loads(r[0])) if r else None


# ------------------------------------------------------------ scoring ---
def _to10(c: Calib, name: str, raw) -> np.ndarray | float:
    return 1 + 9 * c.pct(name, raw)


def score_track(conn: sqlite3.Connection, c: Calib, a: sqlite3.Row) -> None:
    tid = a["track_id"]
    b = load_bars(tid)
    if b is None:
        return
    e_bar_raw = _bar_energy_raw(c, b, a)
    d_bar_raw = _bar_drive_raw(c, b)
    e_bar = _to10(c, "track_energy_raw", e_bar_raw)
    parts = _drive_parts(c, a)
    drive_raw = sum(DRIVE_W[k] * v for k, v in parts.items())
    drive = float(_to10(c, "track_drive_raw", drive_raw))
    # bar drive on the same 1-10 scale: shift bar curve so its main section matches the track score
    d_bar = np.clip(1 + 9 * d_bar_raw + (drive - (1 + 9 * float(np.percentile(d_bar_raw, 75)))), 1, 10)

    bounds = [int(x) for x in b["bounds"]]
    t = b["bar_t"]
    kick = b["bar_kick"]
    n = len(t)
    period = float(np.median(np.diff(t))) if n > 1 else 2.0
    bar_end = np.append(t[1:], t[-1] + period)

    segs = []
    for i in range(len(bounds) - 1):
        s, e = bounds[i], bounds[i + 1]
        segs.append({"s": s, "e": e, "energy": float(np.mean(e_bar[s:e])), "drive": float(np.mean(d_bar[s:e])),
                     "kick": float(np.mean(kick[s:e])), "slope": float(np.polyfit(np.arange(e - s), e_bar[s:e], 1)[0]) if e - s > 2 else 0.0})
    top = max(sg["energy"] for sg in segs)
    for i, sg in enumerate(segs):
        prev = segs[i - 1] if i > 0 else None
        nxt = segs[i + 1] if i + 1 < len(segs) else None
        if i == 0 and len(segs) > 1 and sg["energy"] < top - 0.5:
            lab = "intro"
        elif i == len(segs) - 1 and len(segs) > 1 and sg["energy"] < top - 0.5:
            lab = "outro"
        elif sg["kick"] < 0.35:
            lab = "breakdown"
        elif nxt and nxt["kick"] >= 0.6 and nxt["energy"] > sg["energy"] + 0.4 and sg["slope"] > 0 and sg["kick"] < 0.75:
            lab = "build"
        elif prev and segs[i - 1].get("label") in ("breakdown", "build") and sg["kick"] >= 0.6:
            lab = "drop"
        elif sg["energy"] >= top - 0.35:
            lab = "peak"
        else:
            lab = "groove"
        sg["label"] = lab

    conn.execute("DELETE FROM track_segments WHERE track_id=?", (tid,))
    conn.executemany(
        "INSERT INTO track_segments(track_id, idx, start, end, start_bar, bars, label, energy, drive, kick) VALUES (?,?,?,?,?,?,?,?,?,?)",
        [(tid, i, float(t[sg["s"]]), float(bar_end[sg["e"] - 1]), sg["s"], sg["e"] - sg["s"], sg["label"],
          round(sg["energy"], 2), round(sg["drive"], 2), round(sg["kick"], 2)) for i, sg in enumerate(segs)],
    )

    # mix points (phrase-aligned to 8 bars from the estimated downbeat)
    conn.execute("DELETE FROM track_cues WHERE track_id=?", (tid,))
    kicked = np.where(kick >= 0.75)[0]
    cues = []
    mmss = lambda x: f"{int(x // 60)}:{int(x % 60):02d}"  # noqa: E731
    if len(kicked):
        k0, k1 = int(kicked[0]), int(kicked[-1])
        if k0 <= 1:  # a single partial bar at the very start is not a real beatless intro
            k0 = 0
        if k0 == 0:
            cues.append(("mix_in", float(t[0]), 0, "Kick from the first bar: beat-mix from the start"))
        else:
            cues.append(("mix_in", float(t[0]), 0, f"Beatless intro, {k0} bars"))
            cues.append(("mix_in", float(t[k0]), k0, f"Kick enters at bar {k0 + 1} ({mmss(t[k0])})"))
        tail = n - 1 - k1
        out_bar = max(k0, k1 + 1 - 16)
        cues.append(("mix_out", float(t[out_bar]), out_bar,
                     f"{k1 + 1 - out_bar} bars before the kick ends" + (f"; then {tail} beatless bars" if tail > 1 else "")))
        cues.append(("mix_out", float(bar_end[k1]), k1 + 1, f"Kick ends ({mmss(bar_end[k1])})"))
    else:
        cues.append(("mix_in", float(t[0]), 0, "No steady kick detected: blend by ear"))
    conn.executemany("INSERT INTO track_cues(track_id, kind, time, bar, note) VALUES (?,?,?,?,?)", [(tid, *x) for x in cues])

    energy = float(_to10(c, "track_energy_raw", _main_energy(e_bar_raw)))
    seg_e = [sg["energy"] for sg in segs]
    groove, texture = _describe(c, a, parts)
    n_lib = int(c.q.get("_n_tracks", [0])[0])
    conf = {
        "energy": "measured",
        "drive": "measured",
        "structure": "heuristic",
        "downbeat": round(float(a["downbeat_confidence"] or 0), 2),
        "calibration_tracks": n_lib,
        "note": "Scores are relative to your library" + (" (small library: scores will shift as more tracks are analysed)" if n_lib < 100 else ""),
    }
    conn.execute(
        """INSERT INTO track_dna(track_id, model_version, energy, energy_avg, energy_peak, energy_intro, energy_outro,
               energy_range, drive, groove_json, texture_json, components_json, confidence_json)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
           ON CONFLICT(track_id) DO UPDATE SET model_version=excluded.model_version, computed_at=datetime('now'),
               energy=excluded.energy, energy_avg=excluded.energy_avg, energy_peak=excluded.energy_peak,
               energy_intro=excluded.energy_intro, energy_outro=excluded.energy_outro, energy_range=excluded.energy_range,
               drive=excluded.drive, groove_json=excluded.groove_json, texture_json=excluded.texture_json,
               components_json=excluded.components_json, confidence_json=excluded.confidence_json""",
        (tid, MODEL_VERSION, round(energy, 2), round(float(np.mean(e_bar)), 2), round(max(seg_e), 2),
         round(seg_e[0], 2), round(seg_e[-1], 2), round(max(seg_e) - min(seg_e), 2), round(drive, 2),
         json.dumps(groove), json.dumps(texture),
         json.dumps({"drive": {k: round(v, 3) for k, v in parts.items()}, "drive_weights": DRIVE_W,
                     "energy_weights": BAR_ENERGY_W}),
         json.dumps(conf)),
    )


def _describe(c: Calib, a: sqlite3.Row, drive_parts: dict) -> tuple[dict, dict]:
    def p(name, v):
        return float(c.pct(name, v)) if v is not None and name in c.q else None
    labels = []
    sw, spread = a["swing"], a["swing_spread"]
    if sw is not None:
        if spread is not None and spread > 0.06:
            labels.append(("loose timing", f"off-sixteenths scatter widely (IQR {spread:.2f} beat)"))
        elif sw >= 0.315:
            labels.append(("swung", f"off-sixteenths land at {sw:.2f} of a beat (0.25 straight, 0.33 triplet)"))
        elif sw >= 0.285:
            labels.append(("light swing", f"off-sixteenths at {sw:.2f} of a beat"))
        else:
            labels.append(("straight", f"off-sixteenths at {sw:.2f} of a beat"))
    kc = a["kick_coverage"] or 0
    if kc >= 0.6:
        labels.append(("four-to-the-floor", f"steady kick in {kc:.0%} of bars"))
    elif kc < 0.35 and drive_parts["onset_rate"] > 0.5:
        labels.append(("broken", f"steady kick in only {kc:.0%} of bars, busy percussion"))
    if drive_parts["bass_fill"] > 0.65 and kc >= 0.5:
        labels.append(("rolling", "low end keeps moving between kicks"))
    if drive_parts["perc_ratio"] > 0.7:
        labels.append(("percussive", "percussive energy dominates harmonic content"))
    if drive_parts["onset_rate"] < 0.25:
        labels.append(("minimal", "few events per second"))
    po = p("track_offbeat", a["offbeat"])
    if po is not None and po > 0.75:
        labels.append(("offbeat-driven", "strong accents on the offbeat (hats/bass)"))
    ps = p("track_syncopation", a["syncopation"])
    if ps is not None and ps > 0.75:
        labels.append(("syncopated", "accents between the main beats"))
    groove = {
        "labels": [{"label": l, "basis": b} for l, b in labels],
        "swing": sw, "swing_spread": spread, "kick_coverage": kc,
        "pulse_clarity": a["pulse_clarity"], "bass_fill": a["bass_fill"],
        "onset_rate": a["onset_rate"], "offbeat": a["offbeat"], "syncopation": a["syncopation"],
        "percentiles": {k: round(v, 2) for k, v in drive_parts.items()} | {"offbeat": po, "syncopation": ps},
    }
    pb, pl, pr = p("track_centroid_hz", a["centroid_hz"]), p("track_low_share", a["low_share"]), p("track_lra", a["lra"])
    tl = []
    if pb is not None:
        tl.append(("bright (spectral)" if pb > 0.7 else "dark-toned (spectral)" if pb < 0.3 else "balanced tone", f"spectral centroid {a['centroid_hz']:.0f} Hz, {pb:.0%} percentile"))
    if pl is not None and pl > 0.7:
        tl.append(("bass-heavy", f"{a['low_share']:.0%} of energy below 250 Hz"))
    if pr is not None:
        tl.append(("dynamic" if pr > 0.7 else "compressed" if pr < 0.3 else "moderate dynamics", f"loudness range {a['lra']:.1f} LU"))
    texture = {"labels": [{"label": l, "basis": b} for l, b in tl],
               "brightness": pb, "low_weight": pl, "dynamics": pr, "lufs": a["lufs"], "lra": a["lra"]}
    return groove, texture


def rescore_all(conn: sqlite3.Connection) -> int:
    c = calibrate(conn)
    if c is None:
        return 0
    rows = conn.execute("SELECT * FROM track_analysis").fetchall()
    for r in rows:
        try:
            score_track(conn, c, r)
        except Exception:
            log.exception("DNA scoring failed for track %s", r["track_id"])
    conn.commit()
    log.info("DNA rescored for %d tracks", len(rows))
    from . import mood
    try:
        log.info("mood/vocal/style scored for %d tracks", mood.rescore(conn))
    except Exception:
        log.exception("mood scoring failed")
    return len(rows)


# ------------------------------------------------------------ API helpers ---
ANALYSIS_FIELDS = {"bpm", "key", "energy", "drive", "vocal", "style"}
VOCAL_CLASSES = ("instrumental", "vocal samples", "full vocals", "spoken word", "chants", "chopped vocals")


def set_override(conn: sqlite3.Connection, track_id: int, field: str, value: str | None) -> None:
    from .analysis.keys import parse
    from .mood import AXES
    is_mood = field.startswith("mood:") and field[5:] in AXES
    if field not in ANALYSIS_FIELDS and not is_mood:
        raise ValueError(f"field '{field}' is not editable")
    if value is not None:
        if field == "bpm":
            v = float(value)
            if not 40 <= v <= 250:
                raise ValueError("BPM must be between 40 and 250")
            value = f"{v:.2f}"
        elif field == "key":
            cam = parse(value)
            if not cam:
                raise ValueError(f"unrecognised key '{value}' (use e.g. 8A, Am, F#m, 1m)")
            value = cam
        elif field == "vocal":
            if value not in VOCAL_CLASSES:
                raise ValueError(f"vocal must be one of: {', '.join(VOCAL_CLASSES)}")
        elif field == "style":
            value = value.strip()
            if not value or len(value) > 60:
                raise ValueError("style must be 1-60 characters")
        else:
            v = float(value)
            if not 1 <= v <= 10:
                raise ValueError(f"{field} must be between 1 and 10")
            value = f"{v:.1f}"
        conn.execute(
            "INSERT INTO analysis_overrides(track_id, field, value) VALUES (?,?,?)"
            " ON CONFLICT(track_id, field) DO UPDATE SET value=excluded.value, updated_at=datetime('now')",
            (track_id, field, value))
    else:
        conn.execute("DELETE FROM analysis_overrides WHERE track_id=? AND field=?", (track_id, field))


def track_detail(conn: sqlite3.Connection, track_id: int) -> dict | None:
    import base64
    from .analysis.keys import name
    a = conn.execute("SELECT * FROM track_analysis WHERE track_id=?", (track_id,)).fetchone()
    if a is None:
        return None
    d = conn.execute("SELECT * FROM track_dna WHERE track_id=?", (track_id,)).fetchone()
    out: dict = {"analysis": dict(a)}
    out["analysis"]["key_name"] = name(a["key"])
    out["analysis"]["key_alt_name"] = name(a["key_alt"])
    if d:
        dd = dict(d)
        for k in ("groove_json", "texture_json", "components_json", "confidence_json", "mood_json", "vocal_json", "style_json"):
            dd[k.removesuffix("_json")] = json.loads(dd.pop(k) or "null")
        out["dna"] = dd
    out["segments"] = [dict(r) for r in conn.execute("SELECT * FROM track_segments WHERE track_id=? ORDER BY idx", (track_id,))]
    out["cues"] = [dict(r) for r in conn.execute("SELECT kind, time, bar, note FROM track_cues WHERE track_id=? ORDER BY time", (track_id,))]
    out["overrides"] = {r["field"]: r["value"] for r in conn.execute("SELECT field, value FROM analysis_overrides WHERE track_id=?", (track_id,))}
    from . import userdata
    out["user"] = userdata.track_user(conn, track_id)
    m = conn.execute("SELECT * FROM track_ml WHERE track_id=?", (track_id,)).fetchone()
    if m is not None:
        mm = dict(m)
        mt = json.loads(mm.pop("moodtheme_json") or "{}")
        mm["moodtheme_top"] = sorted(([k, v] for k, v in mt.items()), key=lambda kv: -kv[1])[:8]
        mm["styles"] = json.loads(mm.pop("styles_json") or "[]")
        try:
            z = np.load(config.FEATURE_DIR / f"{track_id}.ml.npz")
            v = z["voice"].astype(float)
            step = max(1, len(v) // 400)
            mm["voice_curve"] = {"hop_s": float(z["patch_hop_s"]) * step,
                                 "values": np.round(v[: len(v) // step * step].reshape(-1, step).max(1), 2).tolist()}
        except Exception:
            mm["voice_curve"] = None
        out["ml"] = mm
    b = load_bars(track_id)
    c = load_calibration(conn)
    if b is not None:
        curves = {"bar_t": b["bar_t"].round(3).tolist(), "kick": b["bar_kick"].round(2).tolist(),
                  "loud": b["bar_loud"].round(1).tolist()}
        if c is not None and "track_energy_raw" in c.q:
            curves["energy"] = np.round(_to10(c, "track_energy_raw", _bar_energy_raw(c, b, a)), 2).tolist()
            drive = d["drive"] if d else 5.0
            d_raw = _bar_drive_raw(c, b)
            curves["drive"] = np.round(np.clip(1 + 9 * d_raw + (drive - (1 + 9 * float(np.percentile(d_raw, 75)))), 1, 10), 2).tolist()
        out["curves"] = curves
        out["waveform"] = {"fps": float(b["wave_fps"]), "n": int(b["wave"].shape[1]),
                           "low": base64.b64encode(b["wave"][0].tobytes()).decode(),
                           "mid": base64.b64encode(b["wave"][1].tobytes()).decode(),
                           "high": base64.b64encode(b["wave"][2].tobytes()).decode()}
        out["grid"] = {"first": float(b["grid"][0]) if len(b["grid"]) else 0.0,
                       "period": float(np.median(np.diff(b["grid"]))) if len(b["grid"]) > 1 else 0.5}
    return out


def validation(conn: sqlite3.Connection) -> dict:
    """Compare analysis with BPM/key tags written by other software (where present)."""
    from .analysis.keys import parse, relation
    rows = conn.execute(
        "SELECT t.id, t.path, t.tag_bpm, t.tag_key, a.bpm, a.bpm_confidence, a.key, a.key_confidence, a.key_alt"
        " FROM tracks t JOIN track_analysis a ON a.track_id=t.id WHERE t.missing=0").fetchall()
    bpm_cat: dict[str, int] = {}
    key_cat: dict[str, int] = {}
    bpm_rows, key_rows = [], []
    for r in rows:
        if r["tag_bpm"]:
            t, m = r["tag_bpm"], r["bpm"]
            dd = abs(t - m)
            cat = ("match" if dd <= 0.5 else "half/double" if min(abs(t - m / 2), abs(t - 2 * m)) <= 0.5
                   else "close (0.5-2 BPM)" if dd <= 2 else "different")
            bpm_cat[cat] = bpm_cat.get(cat, 0) + 1
            if cat != "match":
                bpm_rows.append({"id": r["id"], "file": r["path"].rsplit("/", 1)[-1], "tag": t, "analysed": round(m, 2),
                                 "confidence": round(r["bpm_confidence"], 2), "category": cat})
        tk = parse(r["tag_key"])
        if tk and r["key"]:
            rel = relation(tk, r["key"])
            if rel != "same" and r["key_alt"] and relation(tk, r["key_alt"]) == "same":
                rel = "matches 2nd profile"
            key_cat[rel] = key_cat.get(rel, 0) + 1
            if rel != "same":
                key_rows.append({"id": r["id"], "file": r["path"].rsplit("/", 1)[-1], "tag": tk, "analysed": r["key"],
                                 "alt": r["key_alt"], "confidence": round(r["key_confidence"], 2), "relation": rel})
    return {"tracks_analysed": len(rows), "bpm": {"compared": sum(bpm_cat.values()), "categories": bpm_cat, "disagreements": bpm_rows},
            "key": {"compared": sum(key_cat.values()), "categories": key_cat, "disagreements": key_rows}}
