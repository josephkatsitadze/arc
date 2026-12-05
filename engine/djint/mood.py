"""Interpretation: the brief's 13 emotional axes, vocal class and style, from model estimates
(track_ml) plus Phase 3 measurements.

How an axis is built (and shown to the user as its basis):
  1. each input is turned into its percentile within *your* library (0-1)
  2. the axis is the weighted mean of those percentiles
  3. that composite is mapped to 1-10 by its own percentile in your library
So "darkness 8" means darker than ~80 % of your tracks, according to the listed inputs.
Confidence falls when the inputs disagree with each other, and is capped because these are
model estimates: pretrained mood models were trained on general music, not DJ libraries.
Re-computable in seconds (rescore) - nothing here needs re-analysis.
"""
from __future__ import annotations

import json
import logging
import sqlite3

import numpy as np

from . import config

log = logging.getLogger(__name__)
MOOD_VERSION = "mood-1"
MODEL_CAP = 0.75  # highest confidence a model-estimated axis can reach

# input name -> (description, getter over the merged row dict); "1-x" inverts after ranking
AXES: dict[str, list[tuple[str, float]]] = {
    "darkness":        [("dark_timbre", .3), ("dark_nsynth", .2), ("mt:dark", .3), ("-valence", .2)],
    "brightness":      [("-dark_timbre", .3), ("centroid_hz", .3), ("-dark_nsynth", .2), ("happy", .2)],
    "melancholy":      [("sad", .35), ("mt:melancholic", .3), ("mt:sad", .2), ("-valence", .15)],
    "euphoria":        [("happy", .2), ("party", .15), ("mt:uplifting", .25), ("mt:hopeful+inspiring+positive", .15),
                        ("valence", .1), ("arousal", .15)],
    "tension":         [("arousal", .25), ("-valence", .25), ("mt:dramatic+drama", .2), ("mt:epic+trailer+action", .15),
                        ("-key_strength", .15)],
    "warmth":          [("mt:soft+romantic+love", .3), ("relaxed", .2), ("low_share", .25), ("-aggressive", .25)],
    "aggression":      [("aggressive", .5), ("mt:heavy+powerful", .3), ("arousal", .2)],
    "mystery":         [("mt:dark", .2), ("mt:space+dream+soundscape", .3), ("-key_strength", .15), ("-approachability", .2),
                        ("-valence", .15)],
    "emotional_depth": [("mt:emotional+deep+melodic", .4), ("key_strength", .2), ("engagement", .2), ("-party", .2)],
    "hypnotic":        [("-novelty", .3), ("-energy_range", .2), ("kick_coverage", .15), ("mt:meditative+deep+space", .2),
                        ("-voice_fraction", .15)],
    "sensuality":      [("mt:sexy", .35), ("mt:romantic", .15), ("swing", .2), ("relaxed", .15), ("mt:groovy", .15)],
    "playfulness":     [("mt:fun+funny", .35), ("happy", .2), ("mt:groovy", .15), ("syncopation", .15), ("party", .15)],
    "cinematic":       [("mt:film+movie+trailer+documentary", .4), ("mt:epic", .2), ("style:Stage & Screen+Ambient", .2),
                        ("-danceability", .2)],
}
AXIS_LABELS = {
    "darkness": "Darkness", "brightness": "Brightness", "melancholy": "Melancholy", "euphoria": "Euphoria",
    "tension": "Tension", "warmth": "Warmth", "aggression": "Aggression", "mystery": "Mystery",
    "emotional_depth": "Emotional depth", "hypnotic": "Hypnotic", "sensuality": "Sensuality",
    "playfulness": "Playfulness", "cinematic": "Cinematic",
}
INPUT_LABELS = {
    "dark_timbre": "dark timbre (model)", "dark_nsynth": "dark sound (NSynth model)", "valence": "valence (DEAM)",
    "arousal": "arousal (DEAM)", "centroid_hz": "spectral centroid (measured)", "happy": "happy (model)",
    "sad": "sad (model)", "party": "party (model)", "relaxed": "relaxed (model)", "aggressive": "aggressive (model)",
    "key_strength": "key strength (measured)", "approachability": "approachability (model)",
    "engagement": "engagement (model)", "danceability": "danceability (model)", "low_share": "low-end share (measured)",
    "novelty": "structural change (measured)", "energy_range": "energy range (measured)",
    "kick_coverage": "kick coverage (measured)", "voice_fraction": "vocal presence (model)",
    "swing": "swing (measured)", "syncopation": "syncopation (measured)",
}


def _value(row: dict, name: str) -> float | None:
    if name.startswith("mt:"):
        mt = row.get("moodtheme") or {}
        vals = [mt.get(t) for t in name[3:].split("+")]
        vals = [v for v in vals if v is not None]
        return float(np.mean(vals)) if vals else None
    if name.startswith("style:"):
        styles = row.get("styles") or []
        parents = name[6:].split("+")
        return float(sum(p for s, p in styles if s.split("---")[0] in parents))
    v = row.get(name)
    return None if v is None else float(v)


def _input_label(name: str) -> str:
    if name.startswith("mt:"):
        return "mood tags: " + ", ".join(name[3:].split("+")) + " (model)"
    if name.startswith("style:"):
        return "styles: " + ", ".join(name[6:].split("+")) + " (model)"
    return INPUT_LABELS.get(name, name)


def _rank(values: list[float | None]) -> np.ndarray:
    """Percentile rank 0-1 among non-null values (ties averaged); NaN where null."""
    v = np.array([np.nan if x is None else x for x in values], float)
    ok = ~np.isnan(v)
    out = np.full(len(v), np.nan)
    if ok.sum() < 2:
        return out
    from scipy.stats import rankdata
    out[ok] = (rankdata(v[ok]) - 1) / (ok.sum() - 1)
    return out


def _novelty(track_id: int) -> float | None:
    try:
        z = np.load(config.FEATURE_DIR / f"{track_id}.npz")
        nov = z["novelty"]
        return float(np.mean(nov)) if len(nov) else None
    except Exception:
        return None


def voice_stats(track_id: int) -> tuple[float, float] | None:
    """(fraction, longest run in s) from the per-patch voice curve, median-smoothed over ~5 s so a
    sung verse is not broken into pieces by single patches the model is unsure about."""
    try:
        z = np.load(config.FEATURE_DIR / f"{track_id}.ml.npz")
        v = z["voice"].astype(float)
        hop = float(z["patch_hop_s"])
    except Exception:
        return None
    if len(v) < 5:
        return None
    from scipy.ndimage import median_filter
    on = median_filter(v, size=5, mode="nearest") > 0.5
    longest = cur = 0
    for x in on:
        cur = cur + 1 if x else 0
        longest = max(longest, cur)
    return float(on.mean()), float(longest * hop)


def vocal_class(fraction: float | None, longest: float | None) -> tuple[str | None, float, str]:
    if fraction is None:
        return None, 0.0, ""
    longest = longest or 0.0
    if fraction < 0.06 and longest < 8:
        cls, margin = "instrumental", min((0.06 - fraction) / 0.06, (8 - longest) / 8)
    elif fraction >= 0.3 and longest >= 16:
        cls, margin = "full vocals", min((fraction - 0.3) / 0.3, (longest - 16) / 16, 1.0)
    else:
        cls = "vocal samples"
        margin = min(abs(fraction - 0.06) / 0.06, abs(0.3 - fraction) / 0.3, abs(longest - 16) / 16, 1.0)
    conf = round(float(np.clip(0.4 + 0.5 * margin, 0.2, 0.85)), 2)
    basis = (f"voice detected in {fraction:.0%} of the track, longest continuous stretch {longest:.0f} s "
             "(voice/instrumental model, smoothed over ~5 s). Full vocals = at least 30% and a 16 s stretch; "
             "instrumental = under 6% and nothing longer than 8 s. Spoken word, chants and chopped vocals "
             "are not told apart.")
    return cls, conf, basis


def style(styles: list | None) -> dict | None:
    if not styles:
        return None
    named = [(s.split("---")[-1], s.split("---")[0], p) for s, p in styles]
    primary = named[0]
    secondary = [n for n in named[1:] if n[2] >= 0.08][:3]
    return {
        "primary": primary[0], "primary_parent": primary[1], "primary_p": primary[2],
        "secondary": [{"style": s, "parent": par, "p": p} for s, par, p in secondary],
        "candidates": [{"style": s, "parent": par, "p": p} for s, par, p in named],
        "confidence": round(float(min(0.8, primary[2] * 1.5)), 2),
        "basis": "Discogs-400 style model (taxonomy of Discogs styles). Styles that Discogs does not have, such "
                 "as hypnotic techno, melodic techno or organic house, cannot be detected: add them as tags.",
    }


def rescore(conn: sqlite3.Connection) -> int:
    """Compute mood axes, vocal class and style for every track that has model output."""
    rows = conn.execute("""
        SELECT m.*, a.centroid_hz, a.key_strength, a.low_share, a.kick_coverage, a.swing, a.syncopation,
               d.energy_range
        FROM track_ml m
        JOIN track_dna d ON d.track_id = m.track_id
        LEFT JOIN track_analysis a ON a.track_id = m.track_id""").fetchall()
    if not rows:
        return 0
    data = []
    for r in rows:
        d = dict(r)
        d["moodtheme"] = json.loads(r["moodtheme_json"] or "{}")
        d["styles"] = json.loads(r["styles_json"] or "[]")
        d["novelty"] = _novelty(r["track_id"])
        vs = voice_stats(r["track_id"])
        if vs:
            d["voice_fraction"], d["voice_longest_s"] = vs
        data.append(d)

    names = {n.lstrip("-") for spec in AXES.values() for n, _ in spec}
    raw = {n: [_value(d, n) for d in data] for n in names}
    ranks = {n: _rank(raw[n]) for n in names}

    composite: dict[str, np.ndarray] = {}
    agreement: dict[str, np.ndarray] = {}
    for axis, spec in AXES.items():
        cols, ws = [], []
        for n, w in spec:
            r = ranks[n.lstrip("-")]
            cols.append(1 - r if n.startswith("-") else r)
            ws.append(w)
        m = np.vstack(cols)  # inputs x tracks
        wv = np.array(ws)[:, None] * ~np.isnan(m)
        mm = np.nan_to_num(m)
        tot = wv.sum(0)
        comp = np.where(tot > 0, (mm * wv).sum(0) / np.maximum(tot, 1e-9), np.nan)
        spread = np.sqrt(np.where(tot > 0, (wv * (mm - comp) ** 2).sum(0) / np.maximum(tot, 1e-9), np.nan))
        composite[axis] = comp
        agreement[axis] = np.clip(1 - spread / 0.35, 0, 1)  # spread 0.35 (inputs all over the place) -> 0

    scaled = {axis: _rank(list(np.where(np.isnan(v), None, v))) for axis, v in composite.items()}

    for i, d in enumerate(data):
        moods = {}
        for axis, spec in AXES.items():
            s = scaled[axis][i]
            if np.isnan(s):
                continue
            inputs = []
            for n, w in spec:
                key = n.lstrip("-")
                rv = raw[key][i]
                if rv is None:
                    continue
                inputs.append({"input": _input_label(key), "inverted": n.startswith("-"), "weight": w,
                               "value": round(rv, 4), "percentile": round(float(ranks[key][i]), 3)})
            moods[axis] = {
                "value": round(1 + 9 * float(s), 1),
                "confidence": round(float(MODEL_CAP * (0.35 + 0.65 * agreement[axis][i])), 2),
                "inputs": inputs,
            }
        vc, vconf, vbasis = vocal_class(d["voice_fraction"], d["voice_longest_s"])
        vocal = {"class": vc, "confidence": vconf, "fraction": d["voice_fraction"], "longest_s": d["voice_longest_s"],
                 "female": d["voice_female"], "basis": vbasis}
        st = style(d["styles"])
        conn.execute("UPDATE track_dna SET mood_json=?, vocal_json=?, style_json=?, vocal_class=?, style_primary=? WHERE track_id=?",
                     (json.dumps(moods), json.dumps(vocal), json.dumps(st) if st else None, vc,
                      st["primary"] if st else None, d["track_id"]))
    conn.commit()
    return len(data)
