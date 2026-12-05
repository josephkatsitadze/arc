"""Set Architect intelligence (Phase 5): what fits the next position, and how the set reads.

recommend()  scores every analysed track for one slot on ten criteria from the brief: character,
             energy progression, drive progression, emotional continuity, groove, BPM, harmony,
             texture variation, structure and narrative relevance. Each criterion is 0-1 and has a
             plain-language reason or problem; the total is their weighted mean over the criteria that
             can be judged (no neighbour = no groove/key/texture judgement). Nothing is placed: you
             review the candidates and place them yourself.

analyse()    reads the placed tracks as a story: peaks and valleys, whether the main peak comes too
             early, energy that stays high too long, missing contrast, too many breakdowns, a
             repetitive second half, a disconnected ending, valleys that build anticipation, and how
             each narrative stage is served.

All inputs are the measured and model values from Phases 3-4 (with your corrections applied).
"""
from __future__ import annotations

import sqlite3
import threading

import numpy as np

from . import explorer, sets
from .analysis.keys import relation
from .explorer import AXIS_NAMES, GROOVE_FEATURES, KEY_SCORE
from .mood import AXIS_LABELS

WEIGHTS = {"character": 0.16, "energy": 0.14, "drive": 0.12, "emotion": 0.12, "groove": 0.08, "bpm": 0.10,
           "harmony": 0.08, "texture": 0.05, "structure": 0.05, "narrative": 0.10}
CRITERIA = {"character": "Character compatibility", "energy": "Energy progression", "drive": "Drive progression",
            "emotion": "Emotional continuity", "groove": "Groove compatibility", "bpm": "BPM compatibility",
            "harmony": "Harmonic compatibility", "texture": "Texture variation", "structure": "Structural compatibility",
            "narrative": "Narrative relevance"}
# Emotional intensity of a track (a derived composite, 1-10), used for the intensity curve.
INTENSITY = {"tension": 0.3, "emotional_depth": 0.3, "euphoria": 0.2, "aggression": 0.2}
# What each stage kind looks for in a track's mood (1-10 axes) beyond energy/drive.
STAGE_MOODS = {
    "intro": ["hypnotic", "mystery", "warmth"],
    "development": ["hypnotic", "sensuality", "playfulness"],
    "build": ["tension"],
    "peak": ["tension", "euphoria", "aggression"],
    "release": ["emotional_depth", "melancholy", "cinematic", "warmth"],
    "plateau": ["hypnotic"],
    "resolution": ["emotional_depth", "warmth", "cinematic"],
}
ADJ = {"darkness": "dark", "brightness": "bright", "melancholy": "melancholic", "euphoria": "euphoric", "tension": "tense",
       "warmth": "warm", "aggression": "aggressive", "mystery": "mysterious", "emotional_depth": "emotionally deep",
       "hypnotic": "hypnotic", "sensuality": "sensual", "playfulness": "playful", "cinematic": "cinematic"}
_PERC = GROOVE_FEATURES.index("perc_ratio")

_feat_lock = threading.Lock()
_feat: tuple[tuple, dict] | None = None


def intensity(moods: dict) -> float | None:
    v = [(moods[a], w) for a, w in INTENSITY.items() if a in moods]
    if not v:
        return None
    return round(sum(x * w for x, w in v) / sum(w for _, w in v), 2)


def structure_features(conn: sqlite3.Connection, ix: explorer.Index) -> dict[int, dict]:
    """Per-track mixing structure from Phase 3 segments: intro/outro length (bars) and whether the
    kick is present there, long breakdowns, and the track's own energy range."""
    global _feat
    with _feat_lock:
        if _feat and _feat[0] == ix.signature:
            return _feat[1]
        segs: dict[int, list] = {}
        for r in conn.execute("SELECT track_id, idx, label, bars, energy, kick FROM track_segments ORDER BY track_id, idx"):
            segs.setdefault(r[0], []).append(r)
        er = dict(conn.execute("SELECT track_id, energy_range FROM track_dna"))
        out = {}
        for tid, ss in segs.items():
            first, last = ss[0], ss[-1]
            out[tid] = {"intro_bars": first[3] if first[2] == "intro" else 0,
                        "outro_bars": last[3] if last[2] == "outro" else 0,
                        "long_breakdowns": sum(1 for s in ss if s[2] == "breakdown" and s[3] >= 32),
                        "builds": sum(1 for s in ss if s[2] == "build"),
                        "energy_range": er.get(tid)}
        _feat = (ix.signature, out)
        return out


def _track(ix: explorer.Index, i: int) -> dict:
    r = ix.rows[i]
    return {"id": r["id"], "title": r["title"], "artist": r["artist"], "bpm": r["bpm"], "key": r["key"],
            "energy": r["energy"], "drive": r["drive"], "intensity": intensity(r["moods"]), "moods": r["moods"],
            "vocal_class": r["vocal_class"], "style_primary": r["style_primary"], "duration": r["duration"],
            "artwork_id": r["artwork_id"], "groove_labels": r["groove_labels"], "texture_labels": r["texture_labels"]}


def _bpm_gap(a: float, b: float) -> tuple[float, bool]:
    """Smallest tempo change in % between two BPMs, allowing half/double time; True if half/double."""
    opts = [(abs(b - a) / a, False), (abs(b * 2 - a) / a, True), (abs(b / 2 - a) / a, True)]
    g, hd = min(opts)
    return g * 100, hd


# ---------------------------------------------------------------- slot view ---
def describe(conn: sqlite3.Connection, s: dict) -> dict:
    """The set with each slot's target, placed track and the step from the previous track."""
    ix = explorer.index(conn)
    n = len(s["slots"])
    out = []
    prev = None
    for sl in s["slots"]:
        i = sl["idx"]
        tg = sets.targets(s, i)
        tr = _track(ix, ix.pos[sl["track_id"]]) if sl["track_id"] in ix.pos else None
        step = None
        if tr and prev:
            g, hd = _bpm_gap(prev["bpm"], tr["bpm"]) if prev["bpm"] and tr["bpm"] else (None, False)
            step = {"bpm_pct": None if g is None else round(g, 1), "half_double": hd,
                    "key": relation(prev["key"], tr["key"]),
                    "energy": None if prev["energy"] is None or tr["energy"] is None else round(tr["energy"] - prev["energy"], 1)}
        out.append({**sl, "target": tg, "track": tr, "step": step,
                    "missing": sl["track_id"] is not None and sl["track_id"] not in ix.pos})
        prev = tr  # an empty slot breaks the chain: no step is shown across it
    return {**s, "slots": out, "slot_minutes": round(s["brief"]["duration_min"] / max(n, 1), 2)}


# ----------------------------------------------------------- recommendation ---
def _neighbours(s: dict, ix: explorer.Index, slot: int) -> tuple[int | None, int | None]:
    sl = s["slots"]
    p = sl[slot - 1]["track_id"] if slot > 0 else None
    q = sl[slot + 1]["track_id"] if slot + 1 < len(sl) else None
    return (ix.pos.get(p) if p else None, ix.pos.get(q) if q else None)


def recommend(conn: sqlite3.Connection, s: dict, slot: int, limit: int = 12) -> dict:
    if not 0 <= slot < len(s["slots"]):
        raise ValueError("no such slot")
    ix = explorer.index(conn)
    feats = structure_features(conn, ix)
    b = s["brief"]
    tg = sets.targets(s, slot)
    pi, qi = _neighbours(s, ix, slot)
    used = {x["track_id"] for x in s["slots"] if x["track_id"]}
    placed = [ix.pos[t] for t in used if t in ix.pos]
    centroid = None
    emb_placed = [i for i in placed if ix.has_emb[i]]
    if emb_placed:
        c = ix.emb[emb_placed].mean(0)
        centroid = c / (np.linalg.norm(c) + 1e-9)

    # candidate pool: analysed, not in the set, within the brief's hard limits
    pool = []
    for i, r in enumerate(ix.rows):
        if r["id"] in used or r["energy"] is None or r["bpm"] is None:
            continue
        if b["vocals"] == "instrumental" and r["vocal_class"] == "full vocals":
            continue
        if b["styles_strict"] and b["styles"] and not (set(r["styles"]) & set(b["styles"])):
            continue
        pool.append(i)
    if not pool:
        return {"target": tg, "candidates": [], "directions": [], "pool": 0,
                "message": "No analysed tracks fit the brief's hard limits (vocals / strict styles)."}
    P = np.array(pool)

    # library-relative helpers over the pool
    sim_prev = ix.emb[P] @ ix.emb[pi] if pi is not None and ix.has_emb[pi] else None
    sim_cent = ix.emb[P] @ centroid if centroid is not None else None

    def pct(arr: np.ndarray) -> np.ndarray:
        ok = ~np.isnan(arr)
        out = np.full(len(arr), np.nan)
        if ok.sum():
            order = arr[ok].argsort().argsort()
            out[ok] = order / max(ok.sum() - 1, 1)
        return out

    cent_pct = pct(np.where(ix.has_emb[P], sim_cent, np.nan)) if sim_cent is not None else None
    prev_pct = pct(np.where(ix.has_emb[P], sim_prev, np.nan)) if sim_prev is not None else None

    results = []
    prev = ix.rows[pi] if pi is not None else None
    nxt = ix.rows[qi] if qi is not None else None
    stage = tg["stage"]["kind"]
    for k, i in enumerate(pool):
        r = ix.rows[i]
        f = feats.get(r["id"], {})
        sc: dict[str, float] = {}
        why: dict[str, str] = {}
        bad: dict[str, str] = {}
        m = r["moods"]

        # 1 character: atmosphere axes, styles, identity of what is already in the set
        parts = []
        hi = [a for a in b["atmosphere"] if a in m]
        if hi:
            v = np.mean([(m[a] - 1) / 9 for a in hi])
            parts.append(v)
            strong = [ADJ[a] for a in hi if m[a] >= 6.5]
            weak = [ADJ[a] for a in hi if m[a] <= 3.5]
            if strong:
                why["character"] = "keeps the " + ", ".join(strong[:3]) + " atmosphere"
            elif weak:
                bad["character"] = "not " + " or ".join(weak[:2]) + " enough for the atmosphere you asked for"
        av = [a for a in b["avoid"] if a in m]
        if av:
            worst = max(av, key=lambda a: m[a])
            parts.append(1 - (m[worst] - 1) / 9)
            if m[worst] >= 7:
                bad["character"] = f"too {ADJ[worst]} for this brief ({AXIS_LABELS[worst].lower()} {m[worst]:.1f})"
        if b["styles"]:
            if r["style_primary"] in b["styles"]:
                parts.append(1.0)
                why.setdefault("character", f"is in your chosen styles ({r['style_primary']})")
            elif set(r["styles"]) & set(b["styles"]):
                parts.append(0.6)
            else:
                parts.append(0.15)
                if r["style_primary"]:
                    bad.setdefault("character", f"outside your chosen styles ({r['style_primary']})")
        if cent_pct is not None and not np.isnan(cent_pct[k]):
            parts.append(cent_pct[k])
            if cent_pct[k] >= 0.85:
                why.setdefault("character", "sounds like the rest of the set")
            elif cent_pct[k] <= 0.1:
                bad.setdefault("character", "sounds unlike the rest of the set")
        if parts:
            sc["character"] = float(np.mean(parts))

        # 2-3 energy and drive against the target curve (and the direction of travel)
        for key in ("energy", "drive"):
            val, target = r[key], tg[key]
            if val is None or target is None:
                continue
            gap = val - target
            sc[key] = float(max(0.0, 1 - abs(gap) / 3))
            if abs(gap) <= 0.6:
                if prev and prev[key] is not None and val - prev[key] >= 0.4:
                    why[key] = f"increases {('rhythmic drive' if key == 'drive' else 'energy')} ({prev[key]:.1f} → {val:.1f})"
                else:
                    why[key] = f"sits on the target {key} ({val:.1f} vs {target:.1f})"
            elif gap >= 1.5:
                early = stage in ("intro", "development", "build", "release") and key == "energy"
                bad[key] = (f"{key} {val:.1f} is well above the {target:.1f} this point calls for"
                            + (" — reaches peak energy too early" if early else ""))
            elif gap <= -1.5:
                bad[key] = f"{key} {val:.1f} is well below the {target:.1f} this point calls for" + \
                           (" — too soft for a peak" if stage == "peak" else "")

        # 4 emotional continuity: close to the neighbours' mood, near the intensity and direction targets
        parts = []
        it = intensity(m)
        if it is not None and tg["intensity"] is not None:
            parts.append(max(0.0, 1 - abs(it - tg["intensity"]) / 3))
        for ax, tv in tg["moods"].items():
            if ax in m:
                parts.append(max(0.0, 1 - abs(m[ax] - tv) / 4))
        for nb in (prev, nxt):
            if nb and nb["moods"] and m:
                common = [a for a in AXIS_NAMES if a in m and a in nb["moods"]]
                if common:
                    d = np.sqrt(np.mean([(m[a] - nb["moods"][a]) ** 2 for a in common]))
                    parts.append(max(0.0, 1 - d / 3.5))
                    if nb is prev:
                        jump = max(common, key=lambda a: m[a] - nb["moods"][a])
                        if m[jump] - nb["moods"][jump] >= 3.5 and jump not in b["atmosphere"] and \
                                jump not in STAGE_MOODS.get(stage, []):
                            bad["emotion"] = f"emotionally too {ADJ[jump]} for this section ({AXIS_LABELS[jump].lower()} " \
                                             f"{nb['moods'][jump]:.1f} → {m[jump]:.1f})"
                        elif d <= 1.3:
                            shared = [ADJ[a] for a in common if min(m[a], nb["moods"][a]) >= 6.5]
                            why["emotion"] = "is emotionally continuous with the previous track" + \
                                             (f" (both {', '.join(shared[:2])})" if shared else "")
        if parts:
            sc["emotion"] = float(np.mean(parts))

        # 5 groove compatibility with the previous track
        if prev is not None:
            g1, g0 = ix.groove[i], ix.groove[pi]
            ok = ~np.isnan(g1) & ~np.isnan(g0)
            if ok.sum() >= 3:
                d = float(np.sqrt(np.mean((g1[ok] - g0[ok]) ** 2)))
                sc["groove"] = max(0.0, 1 - d / 0.4)
                shared = [g for g in r["groove_labels"] if g in prev["groove_labels"]]
                if sc["groove"] >= 0.7 and shared:
                    why["groove"] = f"shares the {' / '.join(shared[:2])} groove"
                elif sc["groove"] < 0.3:
                    bad["groove"] = "the groove changes a lot from the previous track"

        # 6 BPM: near the BPM curve, inside the brief's range, mixable with the neighbours
        parts = []
        lo, hi_ = b["bpm_range"]
        g_target, _ = _bpm_gap(tg["bpm"], r["bpm"])
        parts.append(max(0.0, 1 - max(0.0, g_target - 1.5) / 6))
        in_range = lo - 0.5 <= r["bpm"] <= hi_ + 0.5 or lo - 0.5 <= r["bpm"] * 2 <= hi_ + 0.5
        if not in_range:
            parts.append(0.0)
            bad["bpm"] = f"{r['bpm']:.1f} BPM is outside the brief's {lo:g}–{hi_:g} range"
        for nb, label in ((prev, "previous"), (nxt, "next")):
            if nb and nb["bpm"]:
                g, hd = _bpm_gap(nb["bpm"], r["bpm"])
                parts.append(1.0 if g <= 2 else max(0.0, 1 - (g - 2) / 6))
                if label == "previous":
                    if g <= 2 and in_range:
                        d_bpm = r['bpm'] - nb['bpm']
                        why["bpm"] = (f"sits at {r['bpm']:.1f} BPM, the previous track's tempo" if abs(d_bpm) < 0.05 and not hd
                                      else f"sits at {r['bpm']:.1f} BPM, {d_bpm:+.1f} from the previous track" + (" (half/double time)" if hd else ""))
                    elif g > 5:
                        bad["bpm"] = f"needs a {g:.0f} % tempo change from the previous track"
        sc["bpm"] = float(np.mean(parts))

        # 7 harmonic compatibility with the neighbours
        parts = []
        for nb, label in ((prev, "previous"), (nxt, "next")):
            if nb and nb["key"] and r["key"]:
                rel = relation(nb["key"], r["key"])
                parts.append(KEY_SCORE[rel])
                if label == "previous":
                    if rel in ("same", "relative", "fifth"):
                        why["harmony"] = f"is in {r['key']}, which mixes with {nb['key']} ({rel})"
                    elif rel == "other":
                        bad["harmony"] = f"key clash with the previous track ({nb['key']} → {r['key']})"
        if parts:
            sc["harmony"] = float(np.mean(parts))

        # 8 texture variation: some change from the previous track, not a copy and not a jolt
        if prev_pct is not None and not np.isnan(prev_pct[k]):
            c = float(sim_prev[k])
            p_ = prev_pct[k]
            sc["texture"] = 0.2 if c >= 0.9 else float(max(0.0, 1 - abs(p_ - 0.8) * 2.2))
            if c >= 0.9:
                bad["texture"] = "almost the same sound as the previous track"
            elif sc["texture"] >= 0.6:
                more_perc = ix.groove[i][_PERC] - ix.groove[pi][_PERC] if not np.isnan(ix.groove[i][_PERC]) and not np.isnan(ix.groove[pi][_PERC]) else 0
                brighter = m.get("brightness", 0) - prev["moods"].get("brightness", 0) if m and prev["moods"] else 0
                if more_perc >= 0.2:
                    why["texture"] = "introduces more percussion"
                elif brighter >= 1.5:
                    why["texture"] = "brings a brighter sound"
                elif brighter <= -1.5:
                    why["texture"] = "brings a darker sound"
                else:
                    why["texture"] = "brings a fresh sound that still belongs"
            elif p_ <= 0.15:
                bad["texture"] = "a sharp change of sound from the previous track"

        # 9 structure: room to mix in (and out, if a track follows)
        if f:
            parts = [1.0 if f["intro_bars"] >= 16 else 0.6 if f["intro_bars"] >= 8 else 0.3]
            if nxt is not None:
                parts.append(1.0 if f["outro_bars"] >= 16 else 0.6 if f["outro_bars"] >= 8 else 0.3)
            sc["structure"] = float(np.mean(parts))
            if f["intro_bars"] >= 16:
                why["structure"] = f"has {'an' if str(f['intro_bars'])[:1] == '8' or f['intro_bars'] in (11, 18) else 'a'} {f['intro_bars']}-bar intro to mix into"
            elif f["intro_bars"] == 0:
                bad["structure"] = "starts without an intro section: harder to mix in"

        # 10 narrative: what this stage asks of a track
        parts = []
        want = [a for a in STAGE_MOODS.get(stage, []) if a in m]
        if want:
            parts.append(float(np.mean([(m[a] - 1) / 9 for a in want])))
        if stage == "build":
            if prev and prev["energy"] is not None:
                parts.append(1.0 if r["energy"] >= prev["energy"] - 0.2 else 0.3)
            if f.get("energy_range") is not None:
                parts.append(min(1.0, f["energy_range"] / 5))
        elif stage == "release":
            parts.append(1.0 if f.get("long_breakdowns") else 0.5)
            if prev and prev["energy"] is not None:
                parts.append(1.0 if r["energy"] <= prev["energy"] else 0.4)
        elif stage == "peak":
            parts.append(1.0 if (r["vocal_class"] != "full vocals" or b["vocals"] in ("any", "vocal")) else 0.6)
        elif stage == "intro":
            parts.append(1.0 if f.get("intro_bars", 0) >= 16 else 0.5)
        if b["vocals"] == "vocal":
            parts.append(1.0 if r["vocal_class"] == "full vocals" else 0.5 if r["vocal_class"] == "vocal samples" else 0.2)
        elif b["vocals"] == "few" and r["vocal_class"] == "full vocals":
            parts.append(0.5)
        elif b["vocals"] == "instrumental" and r["vocal_class"] == "vocal samples":
            parts.append(0.5)
            bad.setdefault("narrative", "has vocal samples; the brief asks for instrumentals")
        if parts:
            sc["narrative"] = float(np.mean(parts))
            label = tg["stage"]["label"]
            if sc["narrative"] >= 0.7:
                if stage == "build" and f.get("energy_range", 0) and f["energy_range"] >= 4:
                    why["narrative"] = f"fits the {label}: it builds within itself"
                elif stage == "release" and f.get("long_breakdowns"):
                    why["narrative"] = f"fits the {label}: it has a long breakdown"
                elif want:
                    top = max(want, key=lambda a: m[a])
                    why["narrative"] = f"suits the {label} ({ADJ[top]})"
            elif sc["narrative"] <= 0.35:
                bad.setdefault("narrative", f"does not match what the {label} asks for")

        wsum = sum(WEIGHTS[c] for c in sc)
        total = sum(WEIGHTS[c] * v for c, v in sc.items()) / wsum if wsum else 0.0
        # an axis you asked to avoid is a strong preference, not one input among many
        if av and max(m[a] for a in av) >= 7:
            total *= 0.85
        results.append((total, i, sc, why, bad))

    results.sort(key=lambda x: -x[0])

    def pack(res, direction: str | None = None) -> dict:
        total, i, sc, why, bad = res
        order = sorted(sc, key=lambda c: -WEIGHTS[c] * sc[c])
        reasons = [why[c] for c in order if c in why and sc[c] >= 0.6]
        problems = [bad[c] for c in sorted(bad, key=lambda c: sc.get(c, 0))]
        if reasons:
            lead = ("Strong candidate" if total >= 0.75 else "Good candidate" if total >= 0.6 else "Possible") + \
                   " because it " + _join(reasons[:3]) + "."
        else:
            lead = "Fits on paper, but nothing stands out."
        if problems:
            lead += (" But " if reasons else " ") + problems[0] + "."
        return {"track": _track(ix, i), "score": round(total * 100), "criteria": {c: round(v, 3) for c, v in sc.items()},
                "reasons": reasons, "problems": problems, "summary": lead, "direction": direction,
                "unjudged": [c for c in WEIGHTS if c not in sc]}

    # one entry per recording: skip other copies (same artist/title, or near-identical audio)
    def name(i: int):
        r = ix.rows[i]
        return (explorer._stem(r["artist"]), explorer._stem(r["title"])) if r["title"] else None

    taken_names = {name(j) for j in placed} - {None}
    taken_emb = [j for j in placed if ix.has_emb[j]]
    kept: list = []
    kept_emb: list[int] = []
    for x in results:
        if len(kept) >= limit + 150:
            break
        i = x[1]
        nm = name(i)
        if nm and nm in taken_names:
            continue
        if ix.has_emb[i] and (taken_emb or kept_emb) and float((ix.emb[taken_emb + kept_emb] @ ix.emb[i]).max()) >= 0.985:
            continue
        kept.append(x)
        if nm:
            taken_names.add(nm)
        if ix.has_emb[i]:
            kept_emb.append(i)
    results = kept
    if not results:
        return {"target": tg, "candidates": [], "directions": [], "pool": len(pool),
                "message": "Every fitting track is already in the set (or a copy of one)."}
    cands = [pack(x) for x in results[:limit]]
    shown = {c["track"]["id"] for c in cands}

    # alternatives with different musical directions, among good candidates
    top_score = results[0][0]
    good = [x for x in results[:150] if x[0] >= top_score - 0.12]
    dirs = []

    def pick(label: str, keyf, cond=lambda x: True):
        opts = [x for x in good if cond(x) and ix.rows[x[1]]["id"] not in shown and ix.rows[x[1]]["id"] not in {d["track"]["id"] for d in dirs}]
        if opts:
            dirs.append(pack(max(opts, key=keyf), label))

    E = lambda x: ix.rows[x[1]]["energy"] or 0  # noqa: E731
    M = lambda ax: (lambda x: ix.rows[x[1]]["moods"].get(ax, 0))  # noqa: E731
    pick("more energy", E, lambda x: E(x) > (tg["energy"] or 0) + 0.5)
    pick("gentler", lambda x: -E(x), lambda x: E(x) < (tg["energy"] or 10) - 0.5)
    pick("darker", M("darkness"), lambda x: M("darkness")(x) >= 6.5)
    pick("brighter / uplifting", lambda x: M("euphoria")(x) + M("brightness")(x), lambda x: M("euphoria")(x) >= 6.5)
    pick("deeper / emotional", M("emotional_depth"), lambda x: M("emotional_depth")(x) >= 6.5)
    if sim_prev is not None:
        pos = {i: k for k, i in enumerate(pool)}
        pick("a change of sound", lambda x: -float(sim_prev[pos[x[1]]]) if ix.has_emb[x[1]] else -1)
    return {"target": tg, "candidates": cands, "directions": dirs, "pool": len(pool),
            "neighbours": {"previous": _track(ix, pi) if pi is not None else None,
                           "next": _track(ix, qi) if qi is not None else None},
            "weights": WEIGHTS, "criteria": CRITERIA}


def _join(xs: list[str]) -> str:
    return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " and " + xs[-1]


# ------------------------------------------------------------------ analysis ---
def _extrema(e: np.ndarray, kind: str, prom: float) -> list[int]:
    """Indices of peaks (or valleys) whose prominence is at least `prom`."""
    x = e if kind == "peak" else -e
    out = []
    n = len(x)
    for i in range(n):
        if (i > 0 and x[i] < x[i - 1]) or (i < n - 1 and x[i] < x[i + 1]):
            continue
        if i > 0 and x[i] == x[i - 1]:
            continue  # count a flat top once
        left = x[:i][::-1]
        right = x[i + 1:]
        def base(side):
            m = x[i]
            for v in side:
                if v > x[i]:
                    break
                m = min(m, v)
            return m
        lb, rb = base(left), base(right)
        p = x[i] - max(lb, rb) if len(left) and len(right) else x[i] - (lb if len(left) else rb)
        if p >= prom:
            out.append(i)
    return out


def analyse(conn: sqlite3.Connection, s: dict) -> dict:
    """Peak & valley intelligence and narrative evaluation of the placed tracks."""
    ix = explorer.index(conn)
    feats = structure_features(conn, ix)
    b = s["brief"]
    n = len(s["slots"])
    placed = [(sl["idx"], ix.pos[sl["track_id"]]) for sl in s["slots"] if sl["track_id"] in ix.pos]
    placed = [(k, i) for k, i in placed if ix.rows[i]["energy"] is not None]
    findings: list[dict] = []

    def F(sev, title, detail, slots=()):
        findings.append({"severity": sev, "title": title, "detail": detail, "slots": [int(x) for x in slots]})

    if len(placed) < 3:
        return {"findings": [{"severity": "info", "title": "Place a few tracks first",
                              "detail": "Peaks, valleys and the narrative are judged once at least three tracks are placed.",
                              "slots": []}], "peaks": [], "valleys": [], "stages": []}
    slots_i = np.array([k for k, _ in placed])
    E = np.array([ix.rows[i]["energy"] for _, i in placed], float)
    t = (slots_i + 0.5) / n
    mins = lambda k: f"{int(b['duration_min'] * k / n) // 60}:{int(b['duration_min'] * k / n) % 60:02d}"  # noqa: E731
    gaps = [sl["idx"] for sl in s["slots"][: slots_i.max() + 1] if not sl["track_id"]]
    if gaps:
        F("info", f"{len(gaps)} empty position{'s' if len(gaps) > 1 else ''} inside the set",
          "Judged on the placed tracks only; empty positions are skipped.", gaps)

    if int(slots_i.max()) < n - 1:
        F("info", "Judged so far",
          f"Placed up to track {int(slots_i.max()) + 1} of {n}. The ending and the closing section are judged once the last "
          "position is filled, and the main peak once the set is placed past where the brief wants it.", [])

    peaks = _extrema(E, "peak", 1.0)
    valleys = _extrema(E, "valley", 1.0)
    main = int(np.flatnonzero(E == E.max())[-1])
    spans = s["spans"]
    target_main = max((sp for sp in spans if sp["kind"] == "peak"), key=lambda sp: sp["level"], default=None)

    # judgements about the whole shape need the set to be placed that far: an unfinished set is judged so far
    reaches_end = int(slots_i.max()) == n - 1
    placed_to = (int(slots_i.max()) + 1) / n
    target_e = np.array([sets.at(s["curves"]["energy"], x) for x in t])

    # peaks arrive too early
    early = b["structure"] not in ("closing",) and t[main] < 0.4 and len(placed) >= 5
    past_main = reaches_end or (target_main is not None and placed_to >= target_main["t1"])
    if early and not past_main and E[main] >= b["peak_intensity"] - 0.3:
        F("warn", "Peak energy already reached early",
          f"Track {slots_i[main] + 1} ({mins(slots_i[main])}) is already at {E[main]:.1f}, the brief's peak intensity, "
          f"with the set placed up to {mins(int(slots_i.max()) + 1)} of {mins(n)}. That leaves little room for a bigger main peak later"
          + (f" (the brief puts it around {mins(int(target_main['t0'] * n))}–{mins(int(target_main['t1'] * n))})." if target_main else "."),
          [slots_i[main]])
    elif early and past_main:
        later = int((t > t[main]).sum())
        F("warn", "The main peak arrives early",
          f"The highest energy ({E[main]:.1f}) comes at track {slots_i[main] + 1} ({mins(slots_i[main])} of "
          f"{mins(n)}). {later} placed track{'s' if later != 1 else ''} follow with nowhere higher to go."
          + (f" Your brief puts the main peak around {mins(int(target_main['t0'] * n))}–{mins(int(target_main['t1'] * n))}." if target_main else ""),
          [slots_i[main]])
    elif target_main and target_main["t0"] - 0.1 <= t[main] <= target_main["t1"] + 0.1:
        F("good", "The main peak sits where the brief wants it",
          f"Highest energy {E[main]:.1f} at track {slots_i[main] + 1} ({mins(slots_i[main])}), inside “{target_main['label']}”.",
          [slots_i[main]])

    # energy remains high for too long
    high = max(min(b["peak_intensity"], E.max()) - 1.0, 7.0)
    run, best = [], []
    for k in range(len(E)):
        run = run + [k] if E[k] >= high else []
        if len(run) > len(best):
            best = run[:]
    share = len(best) / max(len(placed), 1)
    asked_for = len(best) > 0 and float(target_e[best].mean()) >= high - 0.5  # the brief's own curve is high there
    if len(best) >= 4 and share > 0.35 and b["structure"] not in ("hypnotic",) and not asked_for:
        F("warn", "Energy stays high for too long",
          f"{len(best)} tracks in a row at {high:.1f}+ ({mins(slots_i[best[0]])}–{mins(slots_i[best[-1]] + 1)}), "
          f"{share:.0%} of the placed set, without a breather. Peaks land harder after contrast.",
          slots_i[best])

    # contrast
    spread = float(np.percentile(E, 90) - np.percentile(E, 10))
    deep_valley = any((E[max(0, v - 3):v + 4].max() - E[v]) >= 1.5 for v in valleys)
    if len(placed) >= 6 and spread < 1.5 and not deep_valley:
        sustained = b["structure"] in ("hypnotic", "rolling")
        F("info" if sustained else "warn", "Little contrast",
          f"Energy only spans {spread:.1f} points (10th–90th percentile) and there is no real valley."
          + (" That suits a sustained set, but a single dip can make the return feel bigger." if sustained else
             " Without a dip, the peaks do not stand out."), [])

    # too many breakdowns / valleys
    expected = sets.EXPECTED_VALLEYS[b["breakdowns"]]
    longbd = [slots_i[k] for k, (_, i) in enumerate(placed) if feats.get(ix.rows[i]["id"], {}).get("long_breakdowns", 0)]
    if len(valleys) > expected + 1:
        F("warn", "Many dips",
          f"{len(valleys)} energy valleys for a brief that asks for “{b['breakdowns']}” breakdowns; the set may feel stop-start.",
          slots_i[valleys])
    if len(longbd) > max(2, len(placed) // 3):
        F("info", "Many long breakdowns",
          f"{len(longbd)} of {len(placed)} tracks contain a breakdown of 32 bars or more. Plan which ones you will play through.",
          longbd)

    # valleys that build anticipation (and valleys that lead nowhere)
    for v in valleys:
        after = [p for p in peaks if 0 < p - v <= max(4, round(0.3 * len(E)))]
        if after and E[after[0]] - E[v] >= 1.5:
            F("good", "A valley that builds anticipation",
              f"The dip at track {slots_i[v] + 1} (energy {E[v]:.1f}) sets up the peak at track {slots_i[after[0]] + 1} ({E[after[0]]:.1f}).",
              [slots_i[v], slots_i[after[0]]])
        elif not after and v < len(E) - 2 and E[v + 1:].max() - E[v] < 1.0 and t[v] < 0.8:
            F("info", "A valley that does not lead anywhere",
              f"After the dip at track {slots_i[v] + 1} the energy never climbs back by more than a point.", [slots_i[v]])

    # second half repetitive
    emb_idx = [(k, i) for k, (_, i) in enumerate(placed) if ix.has_emb[i]]
    if len(emb_idx) >= 8:
        half = len(placed) / 2
        A = [i for k, i in emb_idx if k < half]
        B = [i for k, i in emb_idx if k >= half]
        def coh(L):
            if len(L) < 2:
                return None
            S = ix.emb[L] @ ix.emb[L].T
            return float(S[np.triu_indices(len(L), 1)].mean())
        ca, cb = coh(A), coh(B)
        e2 = float(np.std(E[int(np.ceil(half)):]))
        if ca is not None and cb is not None and cb > ca + 0.12 and cb > 0.35 and e2 < 0.9:
            F("warn", "The second half becomes repetitive",
              f"Tracks in the second half sound more alike (similarity {cb:.2f} vs {ca:.2f} in the first half) "
              f"and energy barely moves (spread {e2:.1f}).", slots_i[int(np.ceil(half)):])

    # closing section disconnected (only once the last position is filled: before that there is no ending yet)
    if reaches_end and len(emb_idx) >= 6:
        tail = [i for k, i in emb_idx if k >= len(placed) - max(2, round(len(placed) * 0.15))]
        body = [i for k, i in emb_idx if k < len(placed) - max(2, round(len(placed) * 0.15))]
        if tail and body:
            c = ix.emb[body].mean(0)
            c /= np.linalg.norm(c) + 1e-9
            within = ix.emb[body] @ c
            tail_sim = float((ix.emb[tail] @ c).mean())
            if tail_sim < np.percentile(within, 10):
                F("warn", "The closing section feels disconnected",
                  f"The last {len(tail)} tracks sound less like the rest of the set than 90 % of the set's own tracks do.",
                  slots_i[-len(tail):])
    if reaches_end and len(E) >= 3 and abs(E[-1] - E[-2]) >= 3:
        F("warn", "An abrupt ending", f"Energy jumps {E[-2]:.1f} → {E[-1]:.1f} into the last track.", slots_i[-2:])

    # consecutive steps
    for k in range(1, len(placed)):
        if slots_i[k] - slots_i[k - 1] != 1:
            continue
        a, c = ix.rows[placed[k - 1][1]], ix.rows[placed[k][1]]
        if abs(c["energy"] - a["energy"]) >= 3:
            F("warn", "Abrupt energy change", f"{a['energy']:.1f} → {c['energy']:.1f} between tracks {slots_i[k - 1] + 1} and {slots_i[k] + 1}.",
              [slots_i[k - 1], slots_i[k]])
        if a["bpm"] and c["bpm"]:
            g, _ = _bpm_gap(a["bpm"], c["bpm"])
            if g > 6:
                F("warn", "Large tempo jump", f"{a['bpm']:.1f} → {c['bpm']:.1f} BPM ({g:.0f} %) between tracks {slots_i[k - 1] + 1} and {slots_i[k] + 1}.",
                  [slots_i[k - 1], slots_i[k]])
        if relation(a["key"], c["key"]) == "other":
            F("info", "Key clash", f"{a['key']} → {c['key']} between tracks {slots_i[k - 1] + 1} and {slots_i[k] + 1}.",
              [slots_i[k - 1], slots_i[k]])

    # narrative: how each stage is served
    stages = []
    for sp in spans:
        ks = [k for k in range(len(placed)) if sp["t0"] <= t[k] < sp["t1"] or (sp is spans[-1] and t[k] >= sp["t1"])]
        if not ks:
            stages.append({**{x: sp[x] for x in ("kind", "label", "t0", "t1")}, "tracks": 0, "verdict": "empty", "detail": "no tracks placed yet"})
            continue
        e = E[ks]
        tgt = np.array([sets.at(s["curves"]["energy"], t[k]) for k in ks])
        dev = float(np.mean(e - tgt))
        kind = sp["kind"]
        verdict, detail = "ok", f"energy {e[0]:.1f}" + (f" → {e[-1]:.1f}" if len(e) > 1 else "") + f", target {tgt.mean():.1f}"
        if kind == "build" and len(e) >= 2:
            if e[-1] - e[0] < 0.3:
                verdict, detail = "weak", detail + "; it does not rise"
        elif kind == "release":
            before = [E[k] for k in range(len(placed)) if t[k] < sp["t0"]]
            if before and e.mean() >= max(before[-3:]) - 0.5:
                verdict, detail = "weak", detail + "; no real release from what came before"
        elif kind == "peak" and dev < -1.2:
            verdict, detail = "weak", detail + "; below the peak this stage calls for"
        if abs(dev) > 1.5 and verdict == "ok":
            verdict, detail = "off-target", detail + f"; {abs(dev):.1f} {'above' if dev > 0 else 'below'} the curve"
        stages.append({**{x: sp[x] for x in ("kind", "label", "t0", "t1")}, "tracks": len(ks), "verdict": verdict, "detail": detail,
                       "slots": slots_i[ks].tolist()})
    weak = [st for st in stages if st["verdict"] in ("weak", "off-target")]
    for st in weak:
        F("info", f"{st['label']}: {st['verdict']}", st["detail"] + ".", st.get("slots", []))
    order = {"warn": 0, "info": 1, "good": 2}
    findings.sort(key=lambda f: order[f["severity"]])
    return {"findings": findings, "peaks": slots_i[peaks].tolist(), "valleys": slots_i[valleys].tolist(),
            "main_peak": int(slots_i[main]), "stages": stages}
