"""Transition intelligence (Phase 6): how well track A mixes into track B, and why.

Everything here is read from measurements the analysis already stored:
  * per-track values (BPM, key, energy, drive, moods, groove, sound embedding) from the explorer index;
  * per-bar values (kick, bass, onset density, loudness) and the beat grid from features/<id>.npz;
  * sections (intro / groove / breakdown / ...) from track_segments;
  * the voice/instrumental curve from features/<id>.ml.npz.

A transition is judged for a concrete plan: A's bar where the overlap starts (out_bar), B's bar that
lands on it (in_bar) and the overlap length in bars. The default plan is a suggestion; you can move it.
Harmonic mixing is not treated as mandatory: any flagged problem can be accepted as intentional,
and an accepted problem no longer counts against the score.
"""
from __future__ import annotations

import json
import re
import sqlite3

import numpy as np

from . import config, explorer
from .analysis.keys import relation
from .architect import ADJ, _bpm_gap, _join
from .dna import load_bars
from .explorer import AXIS_NAMES, GROOVE_FEATURES, KEY_SCORE
from .mood import AXIS_LABELS

WEIGHTS = {"tempo": 0.11, "harmony": 0.10, "energy": 0.11, "drive": 0.07, "mood": 0.12, "groove": 0.08,
           "density": 0.06, "bass": 0.09, "vocals": 0.06, "structure": 0.07, "sections": 0.06, "phrase": 0.07}
CRITERIA = {"tempo": "BPM difference", "harmony": "Harmonic relationship", "energy": "Energy difference",
            "drive": "Drive difference", "mood": "Mood compatibility", "groove": "Groove compatibility",
            "density": "Frequency density in the overlap", "bass": "Bassline interaction",
            "vocals": "Vocal overlap", "structure": "Structural compatibility",
            "sections": "Available intro / outro", "phrase": "Phrase alignment"}
FLAGS = {"abrupt_energy": "Abrupt energy change", "conflicting_bass": "Conflicting basslines",
         "vocal_overlap": "Excessive vocal overlap", "similar_tracks": "Similar tracks played consecutively",
         "repetitive": "Repetitive arrangements", "harmonic_clash": "Harmonic clash",
         "phrase_mismatch": "Incompatible phrase structures", "tempo_gap": "Large tempo change"}
# which criterion a flag weighs on: accepting the flag takes that criterion out of the score
FLAG_CRITERION = {"abrupt_energy": "energy", "conflicting_bass": "bass", "vocal_overlap": "vocals",
                  "harmonic_clash": "harmony", "phrase_mismatch": "phrase", "tempo_gap": "tempo",
                  "similar_tracks": None, "repetitive": None}
OVERLAPS = (4, 8, 16, 32, 64)
MAIN_KICK = 0.75


# ------------------------------------------------------------------- one deck ---
def deck(conn: sqlite3.Connection, ix: explorer.Index, tid: int) -> dict:
    """Everything the transition rules need about one track."""
    if tid not in ix.pos:
        raise ValueError(f"track {tid} is not in the library")
    r = ix.rows[ix.pos[tid]]
    a = conn.execute("SELECT * FROM track_analysis WHERE track_id=?", (tid,)).fetchone()
    b = load_bars(tid)
    if a is None or b is None or len(b.get("bar_t", [])) < 8:
        raise ValueError(f"“{r['title']}” is not analysed yet")
    grid = b["grid"]
    period = float(np.median(np.diff(grid))) if len(grid) > 1 else 60.0 / (a["bpm"] or 120)
    bar_t = b["bar_t"].astype(float)
    kick = b["bar_kick"].astype(float)
    kicked = np.flatnonzero(kick >= MAIN_KICK)
    segs = [dict(x) for x in conn.execute("SELECT start_bar, bars, label, energy FROM track_segments WHERE track_id=? ORDER BY idx", (tid,))]
    main = kick >= MAIN_KICK if kicked.size >= 8 else np.ones(len(kick), bool)
    bass = (b["bar_low_share"] * b["bar_bass_fill"]).astype(float)
    voice = None
    try:
        with np.load(config.FEATURE_DIR / f"{tid}.ml.npz") as z:
            from scipy.ndimage import median_filter
            v = z["voice"].astype(float)
            voice = (median_filter(v, size=5, mode="nearest") > 0.5, float(z["patch_hop_s"]))
    except Exception:
        pass
    first_main = next((s["start_bar"] for s in segs if s["label"] not in ("intro",)), int(kicked[0]) if kicked.size else 0)
    return {
        "id": tid, "row": r, "i": ix.pos[tid], "a": dict(a), "bars": b, "n": len(bar_t), "bar_t": bar_t,
        "period": period, "bar_s": 4 * period, "bpm_grid": 60.0 / period, "kick": kick,
        "k0": int(kicked[0]) if kicked.size else None, "k1": int(kicked[-1]) if kicked.size else None,
        "segs": segs, "bounds": sorted({s["start_bar"] for s in segs}),
        "first_main": int(first_main),
        "bass": bass, "bass_ref": float(np.median(bass[main])) or 1e-9,
        "dens": b["bar_onset_rate"].astype(float), "dens_ref": float(np.median(b["bar_onset_rate"][main])) or 1e-9,
        "voice": voice,
    }


def bar_time(d: dict, k: float) -> float:
    """Downbeat time of bar k (beyond the analysed bars, extrapolated on the grid)."""
    n = d["n"]
    if 0 <= k < n:
        return float(d["bar_t"][int(k)]) + (k - int(k)) * d["bar_s"]
    if k < 0:
        return float(d["bar_t"][0]) + k * d["bar_s"]
    return float(d["bar_t"][-1]) + (k - (n - 1)) * d["bar_s"]


def _win(d: dict, start: int, length: int) -> slice:
    return slice(max(0, start), max(0, min(d["n"], start + length)))


def _voice_share(d: dict, start: int, length: int) -> float | None:
    if d["voice"] is None:
        return None
    on, hop = d["voice"]
    t0, t1 = bar_time(d, start), bar_time(d, start + length)
    seg = on[int(max(0, t0) / hop): max(int(max(0, t0) / hop) + 1, int(t1 / hop))]
    return float(seg.mean()) if seg.size else 0.0


# ------------------------------------------------------------------- the plan ---
def suggest(A: dict, B: dict) -> dict:
    """A default plan: B's intro plays under A's last beat-driven bars, so B's main section arrives
    as A leaves. Phrase lengths are snapped to 8/16/32 bars."""
    # A: the overlap ends where A's kick ends, on the 4-bar phrase grid (sections start on it)
    a_end = (A["k1"] + 1) if A["k1"] is not None else A["n"]
    a_end = max(4, a_end // 4 * 4)  # rounded down: the overlap never runs past A's last kick
    while a_end > A["n"]:
        a_end -= 4
    intro = B["first_main"] // 4 * 4
    want = max((L for L in OVERLAPS if 8 <= L <= 32 and L <= max(intro, 8)), default=8)
    L = max((x for x in OVERLAPS if x <= min(want, a_end)), default=4)
    in_bar = intro - L if intro >= L else 0
    out_bar = max(0, a_end - L)
    return {"out_bar": int(out_bar), "in_bar": int(in_bar), "bars": int(L)}


def _clamp_plan(A: dict, B: dict, p: dict) -> dict:
    L = int(min(max(int(p.get("bars") or 16), 1), 128))
    out_bar = int(min(max(int(p.get("out_bar") or 0), 0), A["n"] - 1))
    in_bar = int(min(max(int(p.get("in_bar") or 0), 0), B["n"] - 1))
    return {"out_bar": out_bar, "in_bar": in_bar, "bars": L}


def stored(conn: sqlite3.Connection, a_id: int, b_id: int) -> dict | None:
    r = conn.execute("SELECT * FROM transitions WHERE a_id=? AND b_id=?", (a_id, b_id)).fetchone()
    if r is None:
        return None
    d = dict(r)
    d["accepted"] = json.loads(d.pop("accepted_json") or "[]")
    d["settings"] = json.loads(d.pop("settings_json") or "null")
    return d


def save(conn: sqlite3.Connection, a_id: int, b_id: int, *, plan: dict | None = None, reset_plan: bool = False,
         accepted: list[str] | None = None, settings: dict | None = None, rating: int | None = None,
         note: str | None = None, clear_rating: bool = False) -> None:
    for x in accepted or []:
        if x not in FLAGS:
            raise ValueError(f"unknown flag {x}")
    if rating is not None and not 1 <= rating <= 5:
        raise ValueError("rating must be 1-5")
    cur = stored(conn, a_id, b_id) or {"out_bar": None, "in_bar": None, "bars": None, "accepted": [],
                                       "settings": None, "rating": None, "note": None}
    if reset_plan:
        cur["out_bar"] = cur["in_bar"] = cur["bars"] = None
    if plan:
        for k in ("out_bar", "in_bar", "bars"):
            if plan.get(k) is not None:
                cur[k] = int(plan[k])
    if accepted is not None:
        cur["accepted"] = sorted(set(accepted))
    if settings is not None:
        cur["settings"] = settings
    if rating is not None or clear_rating:
        cur["rating"] = rating
    if note is not None:
        cur["note"] = note.strip()[:2000] or None
    conn.execute(
        """INSERT INTO transitions(a_id, b_id, out_bar, in_bar, bars, accepted_json, settings_json, rating, note)
           VALUES (?,?,?,?,?,?,?,?,?)
           ON CONFLICT(a_id, b_id) DO UPDATE SET out_bar=excluded.out_bar, in_bar=excluded.in_bar, bars=excluded.bars,
             accepted_json=excluded.accepted_json, settings_json=excluded.settings_json, rating=excluded.rating,
             note=excluded.note, updated_at=datetime('now')""",
        (a_id, b_id, cur["out_bar"], cur["in_bar"], cur["bars"], json.dumps(cur["accepted"]),
         json.dumps(cur["settings"]) if cur["settings"] is not None else None, cur["rating"], cur["note"]))


# ----------------------------------------------------------------- evaluation ---
def _lab(ax: str) -> str:
    return AXIS_LABELS.get(ax, ax).lower()


def _n(k: int, word: str) -> str:
    return f"{k} {word}" + ("" if k == 1 else "s")


def _labels_in(d: dict, start: int, length: int) -> list[str]:
    out = []
    for s in d["segs"]:
        if s["start_bar"] < start + length and s["start_bar"] + s["bars"] > start and s["label"] not in out:
            out.append(s["label"])
    return out


def evaluate(conn: sqlite3.Connection, a_id: int, b_id: int, plan: dict | None = None,
             accepted: list[str] | None = None) -> dict:
    """Score the transition A → B (1-100) with reasons, problems, flags and the plan it was judged on."""
    if a_id == b_id:
        raise ValueError("a transition needs two different tracks")
    ix = explorer.index(conn)
    A, B = deck(conn, ix, a_id), deck(conn, ix, b_id)
    st = stored(conn, a_id, b_id)
    sug = suggest(A, B)
    base = {k: (st or {}).get(k) for k in ("out_bar", "in_bar", "bars")}
    base = {k: (v if v is not None else sug[k]) for k, v in base.items()}
    p = _clamp_plan(A, B, {**base, **{k: v for k, v in (plan or {}).items() if v is not None}})
    if accepted is None:
        accepted = (st or {}).get("accepted", [])
    ra, rb = A["row"], B["row"]
    out, L, inb = p["out_bar"], p["bars"], p["in_bar"]

    sc: dict[str, float] = {}
    conf: dict[str, float] = {}
    why: dict[str, str] = {}
    bad: dict[str, str] = {}
    flags: dict[str, str] = {}

    # tempo
    if ra["bpm"] and rb["bpm"]:
        g, hd = _bpm_gap(ra["bpm"], rb["bpm"])
        sc["tempo"] = 1.0 if g <= 1 else max(0.0, 1 - (g - 1) / 7)
        semis = 12 * np.log2(1 + g / 100)
        txt = f"{ra['bpm']:.1f} → {rb['bpm']:.1f} BPM" + (" (half/double time)" if hd else "")
        if g <= 1.5:
            why["tempo"] = f"tempos within {g:.1f} % ({txt}): an inaudible adjustment"
        elif g <= 4:
            why["tempo"] = f"a {g:.1f} % tempo adjustment ({txt})"
        else:
            bad["tempo"] = f"needs a {g:.1f} % tempo change ({txt}): audible with key lock, or a {semis:.1f}-semitone pitch shift without"
            flags["tempo_gap"] = bad["tempo"]
        conf["tempo"] = min(ra["bpm_confidence"] or 0.5, rb["bpm_confidence"] or 0.5)

    # harmony
    rel = relation(ra["key"], rb["key"])
    if rel:
        sc["harmony"] = KEY_SCORE[rel]
        conf["harmony"] = min(ra["key_confidence"] or 0.5, rb["key_confidence"] or 0.5)
        names = {"same": "the same key", "relative": "relative keys", "fifth": "a fifth apart", "parallel": "parallel keys"}
        unsure = " (key detection is unsure for one of them)" if conf["harmony"] < 0.35 else ""
        if rel != "other":
            why["harmony"] = f"{ra['key']} → {rb['key']}: {names[rel]}{unsure}"
        else:
            bad["harmony"] = f"keys clash ({ra['key']} → {rb['key']}){unsure}; fine if intended, or keep the overlap short"
            flags["harmonic_clash"] = bad["harmony"]

    # energy & drive (main sections), and what actually meets in the overlap
    if ra["energy"] is not None and rb["energy"] is not None:
        dE = rb["energy"] - ra["energy"]
        sc["energy"] = 1.0 if -0.6 <= dE <= 1.5 else max(0.0, 1 - (abs(dE) - (0.6 if dE < 0 else 1.5)) / 3)
        e_txt = f"{ra['energy']:.1f} → {rb['energy']:.1f}"
        if abs(dE) >= 3:
            bad["energy"] = f"an abrupt energy change ({e_txt})"
            flags["abrupt_energy"] = bad["energy"]
        elif dE > 1.5:
            bad["energy"] = f"a big lift in energy ({e_txt}); it works as a deliberate push"
        elif dE < -0.6:
            bad["energy"] = f"drops the energy ({e_txt})"
        elif dE >= 0.3:
            why["energy"] = f"lifts the energy slightly ({e_txt})"
        else:
            why["energy"] = f"holds the energy level ({e_txt})"
    if ra["drive"] is not None and rb["drive"] is not None:
        dD = rb["drive"] - ra["drive"]
        sc["drive"] = 1.0 if -0.8 <= dD <= 1.5 else max(0.0, 1 - (abs(dD) - 1.0) / 3)
        if dD >= 0.5:
            why["drive"] = f"increases rhythmic drive ({ra['drive']:.1f} → {rb['drive']:.1f})"
        elif dD <= -2:
            bad["drive"] = f"loses a lot of rhythmic drive ({ra['drive']:.1f} → {rb['drive']:.1f})"
        elif abs(dD) < 0.5:
            why["drive"] = "keeps the same rhythmic push"

    # mood
    ma, mb = ix.moods[A["i"]], ix.moods[B["i"]]
    ok = ~(np.isnan(ma) | np.isnan(mb))
    shared_moods: list[str] = []
    if ok.sum() >= 5:
        diff = np.abs(ma[ok] - mb[ok])
        sc["mood"] = float(np.clip(1 - (diff.mean() - 0.6) / 2.5, 0, 1))
        axes = [ax for j, ax in enumerate(AXIS_NAMES) if ok[j]]
        shared_moods = [ADJ.get(ax, _lab(ax)) for ax, x, y in zip(axes, ma[ok], mb[ok]) if x >= 6.5 and y >= 6.5][:2]
        big = sorted(((y - x, ax) for ax, x, y in zip(axes, ma[ok], mb[ok]) if abs(y - x) >= 3), key=lambda t: -abs(t[0]))
        if shared_moods:
            why["mood"] = f"both share a {', '.join(shared_moods)} atmosphere"
        elif diff.mean() < 1.0:
            why["mood"] = "similar mood throughout"
        if big:
            dv, ax = big[0]
            j = AXIS_NAMES.index(ax)
            bad["mood"] = f"B is much {'more' if dv > 0 else 'less'} {ADJ.get(ax, _lab(ax))} ({ma[j]:.1f} → {mb[j]:.1f})"

    # groove
    ga, gb = ix.groove[A["i"]], ix.groove[B["i"]]
    okg = ~(np.isnan(ga) | np.isnan(gb))
    shared_groove = [x for x in ra["groove_labels"] if x in rb["groove_labels"]]
    if okg.sum() >= 4:
        gd = float(np.abs(ga[okg] - gb[okg]).mean())
        sc["groove"] = float(np.clip(1 - (gd - 0.1) * 2.5, 0, 1))
        if shared_groove:
            why["groove"] = f"both share a {shared_groove[0].lower()} groove"
        elif gd < 0.15:
            why["groove"] = "similar groove (swing, syncopation, kick pattern)"
        elif gd > 0.35:
            bad["groove"] = "different grooves (swing, syncopation, kick pattern): the beats may rub during a long blend"

    # what meets in the overlap: bass, density, vocals
    wa, wb = _win(A, out, L), _win(B, inb, L)
    bass_a = float(A["bass"][wa].mean() / A["bass_ref"]) if wa.stop > wa.start else 0.0
    bass_b = float(B["bass"][wb].mean() / B["bass_ref"]) if wb.stop > wb.start else 0.0
    if bass_a >= 0.6 and bass_b >= 0.6:
        if rel == "other":
            sc["bass"] = 0.15
            bad["bass"] = "both basslines play through the overlap in clashing keys"
            flags["conflicting_bass"] = bad["bass"]
        else:
            sc["bass"] = 0.6
            bad["bass"] = "both basslines play through the overlap: swap the bass on a phrase rather than layering"
    else:
        sc["bass"] = 1.0
        who = "only A carries bass" if bass_a >= 0.6 else "only B carries bass" if bass_b >= 0.6 else "little bass on either side"
        why["bass"] = f"{who} in the overlap: the low end stays clean"
    dens_a = float(A["dens"][wa].mean() / A["dens_ref"]) if wa.stop > wa.start else 0.0
    dens_b = float(B["dens"][wb].mean() / B["dens_ref"]) if wb.stop > wb.start else 0.0
    if dens_a >= 0.85 and dens_b >= 0.85:
        sc["density"] = 0.5 if L >= 16 else 0.75
        bad["density"] = "both are at full density in the overlap: thin out one side's mids/highs or shorten the blend"
    else:
        sc["density"] = 1.0
        why["density"] = "room in the overlap: one side is sparse while the other plays"
    va, vb = _voice_share(A, out, L), _voice_share(B, inb, L)
    if va is not None and vb is not None:
        if va >= 0.25 and vb >= 0.25:
            sc["vocals"] = 0.2
            bad["vocals"] = f"vocals in both tracks during the overlap (A {va:.0%}, B {vb:.0%} of it)"
            flags["vocal_overlap"] = bad["vocals"]
        else:
            sc["vocals"] = 1.0
            if va >= 0.25 or vb >= 0.25:
                why["vocals"] = f"vocals only from {'A' if va >= 0.25 else 'B'} in the overlap"

    # structure: what plays against what, and the intro/outro available
    la, lb = _labels_in(A, out, L), _labels_in(B, inb, L)
    s_struct, s_notes = 1.0, []
    if "breakdown" in la and L >= 8:
        s_struct -= 0.3
        s_notes.append("A breaks down during the overlap, so B carries the beat alone for a while")
    if bass_b >= 0.9 and B["kick"][wb].mean() >= MAIN_KICK and inb >= B["first_main"]:
        s_struct -= 0.35
        s_notes.append("B enters at full arrangement, with no intro to blend")
    if "breakdown" in lb and "breakdown" in la:
        s_struct -= 0.2
        s_notes.append("both tracks are in a breakdown at once: the floor loses the beat")
    sc["structure"] = max(0.0, s_struct)
    if s_notes:
        bad["structure"] = "; ".join(s_notes)
    else:
        what_b = "intro" if "intro" in lb and len(lb) == 1 else "/".join(lb) or "start"
        why["structure"] = f"B's {what_b} plays over A's {'/'.join(la) or 'ending'}"

    a_beat = ((A["k1"] + 1) - out) if A["k1"] is not None else A["n"] - out
    b_intro = max(0, B["first_main"] - inb)
    a_left = A["n"] - out
    s_sec = min(1.0, max(0, min(a_beat, L)) / L) * (0.6 + 0.4 * min(1.0, b_intro / 8))
    sc["sections"] = float(s_sec)
    sec_txt = f"A gives {_n(max(0, a_beat), 'bar')} of beat from the mix-out point; B has {_n(b_intro, 'bar')} before its main section"
    if a_left < L:
        bad["sections"] = f"A ends {_n(L - a_left, 'bar')} before the overlap does"
    elif a_beat < L:
        bad["sections"] = f"A's beat stops {_n(L - max(0, a_beat), 'bar')} before the overlap ends ({sec_txt})"
    elif s_sec >= 0.8:
        why["sections"] = sec_txt
    else:
        bad["sections"] = sec_txt

    # phrase alignment. Sections start on a 4-bar grid counted from each track's first downbeat,
    # so a mix point is "on the phrase" when its bar is a multiple of 4 (of 8 for the longer phrase).
    on4 = out % 4 == 0 and inb % 4 == 0
    on8 = on4 and out % 8 == inb % 8
    s_ph = 1.0 if on8 else 0.75 if on4 else 0.2
    grid_bad = [x["row"]["title"] for x in (A, B) if not x["a"].get("tempo_stable")]
    db_conf = min(A["a"].get("downbeat_confidence") or 0, B["a"].get("downbeat_confidence") or 0)
    conf["phrase"] = 0.4 if db_conf < 0.3 else 0.8
    if grid_bad:
        s_ph *= 0.7
    sc["phrase"] = float(s_ph)
    # section changes inside the overlap, in overlap bars
    ch_a = [x - out for x in A["bounds"] if out < x < out + L]
    ch_b = [x - inb for x in B["bounds"] if inb < x < inb + L]
    together = sorted(set(ch_a) & set(ch_b))
    ph_notes = []
    if not on4:
        ph_notes.append(f"the mix points are off the 4-bar phrase (A at bar {out % 4 + 1} of 4, B at bar {inb % 4 + 1} of 4): "
                        "section changes will land mid-phrase")
        flags["phrase_mismatch"] = ph_notes[-1]
    elif not on8:
        ph_notes.append("8-bar phrases are offset by 4 bars: changes land on the half-phrase")
    if grid_bad:
        ph_notes.append(f"tempo drifts in {_join(grid_bad)}: beats may slip during a long blend")
    if ph_notes:
        bad["phrase"] = "; ".join(ph_notes)
    if together:
        why["phrase"] = f"A and B change section together, {_n(together[0], 'bar')} into the overlap"
    elif on8:
        b_main = B["first_main"] - inb
        why["phrase"] = ("both mix points sit on the 8-bar phrase" +
                         (f"; B's main section arrives as the overlap ends" if b_main == L else ""))

    # similarity / repetition (not scored as a criterion: a flag for set context)
    similarity = None
    if ix.has_emb[A["i"]] and ix.has_emb[B["i"]]:
        similarity = float(ix.emb[A["i"]] @ ix.emb[B["i"]])
        if similarity >= 0.9:
            flags["similar_tracks"] = f"the two tracks sound very alike (sound similarity {similarity:.2f}); back to back they may blur together"
    seq_a = [s["label"] for s in A["segs"]]
    seq_b = [s["label"] for s in B["segs"]]
    if seq_a == seq_b and len(seq_a) >= 4 and abs(A["n"] - B["n"]) <= 0.1 * A["n"] and (similarity or 0) >= 0.75:
        flags["repetitive"] = "near-identical arrangements (same section order and length)"

    # combine
    accepted = [x for x in accepted if x in flags]
    excluded = {FLAG_CRITERION[x] for x in accepted if FLAG_CRITERION.get(x)}
    wsum = tot = 0.0
    for k, v in sc.items():
        if k in excluded:
            continue
        w = WEIGHTS[k] * (0.5 + 0.5 * conf.get(k, 1.0))
        wsum += w
        tot += w * v
    s01 = tot / wsum if wsum else 0.5
    if "similar_tracks" in flags and "similar_tracks" not in accepted:
        s01 *= 0.9
    score = int(round(1 + 99 * s01))
    return {
        "a": _brief(ra), "b": _brief(rb), "plan": p, "suggested": sug, "custom_plan": any(base[k] != sug[k] for k in sug),
        "score": score, "summary": _summary(score, A, B, why, bad, flags, accepted, shared_moods, shared_groove),
        "criteria": {k: round(v, 2) for k, v in sc.items()}, "excluded": sorted(excluded),
        "reasons": why, "problems": bad,
        "flags": [{"id": k, "label": FLAGS[k], "detail": v, "accepted": k in accepted} for k, v in flags.items()],
        "overlap": {"bass_a": round(bass_a, 2), "bass_b": round(bass_b, 2), "density_a": round(dens_a, 2),
                    "density_b": round(dens_b, 2), "voice_a": va, "voice_b": vb, "sections_a": la, "sections_b": lb,
                    "a_beat_bars": int(max(0, a_beat)), "b_intro_bars": int(b_intro)},
        "similarity": similarity,
        "decks": {"a": _deck_info(A), "b": _deck_info(B)},
        "user": {k: (st or {}).get(k) for k in ("rating", "note", "settings")},
        "weights": WEIGHTS, "labels": CRITERIA,
    }


def _brief(r: dict) -> dict:
    return {"id": r["id"], "title": r["title"], "artist": r["artist"], "bpm": r["bpm"], "key": r["key"],
            "energy": r["energy"], "drive": r["drive"], "vocal_class": r["vocal_class"], "artwork_id": r["artwork_id"],
            "duration": r["duration"], "style_primary": r["style_primary"]}


def _deck_info(d: dict) -> dict:
    return {"n_bars": d["n"], "bar_s": round(d["bar_s"], 4), "bpm_grid": round(d["bpm_grid"], 2),
            "first_main": d["first_main"], "kick_first": d["k0"], "kick_last": d["k1"],
            "bounds": d["bounds"], "bar_t0": round(float(d["bar_t"][0]), 4),
            "tempo_stable": bool(d["a"].get("tempo_stable")), "downbeat_confidence": d["a"].get("downbeat_confidence"),
            "lufs": d["a"].get("lufs")}


def _summary(score, A, B, why, bad, flags, accepted, shared_moods, shared_groove) -> str:
    verdict = ("Strong transition." if score >= 80 else "Good transition." if score >= 65 else
               "Workable transition." if score >= 50 else "Difficult transition." if score >= 35 else "Weak transition.")
    parts = [verdict]
    share = []
    if shared_groove:
        share.append(f"a {shared_groove[0].lower()} groove")
    if shared_moods:
        share.append(f"a {', '.join(shared_moods)} atmosphere")
    if share:
        parts.append(f"Both tracks share {' and '.join(share)}.")
    ra, rb = A["row"], B["row"]
    changes = []
    if ra["energy"] is not None and rb["energy"] is not None:
        dE = rb["energy"] - ra["energy"]
        if 0.3 <= dE <= 1.5:
            changes.append("slightly more energy")
        elif dE > 1.5:
            changes.append("a clear lift in energy")
        elif dE <= -0.6:
            changes.append("a drop in energy")
    ca, cb = A["a"].get("centroid_hz"), B["a"].get("centroid_hz")
    pa, pb = A["a"].get("perc_ratio"), B["a"].get("perc_ratio")
    if ca and cb and cb > ca * 1.15:
        changes.append("brighter percussion" if pb and pa and pb >= pa else "a brighter sound")
    elif ca and cb and cb < ca / 1.15:
        changes.append("a darker, rounder sound")
    if ra["drive"] is not None and rb["drive"] is not None and rb["drive"] - ra["drive"] >= 0.8:
        changes.append("more rhythmic drive")
    if changes:
        natural = ra["energy"] is not None and rb["energy"] is not None and -0.2 <= rb["energy"] - ra["energy"] <= 1.5
        parts.append(f"The second track introduces {_join(changes)}" + (", creating a natural progression." if natural else "."))
    open_flags = [k for k in flags if k not in accepted]
    if open_flags:
        parts.append("Watch out: " + _join([flags[k] for k in open_flags[:2]]) + ".")
    elif bad:
        k = next(iter(bad))
        parts.append(f"Note: {bad[k]}.")
    if accepted:
        parts.append(f"Accepted as intentional: {_join([FLAGS[k].lower() for k in accepted])}.")
    return " ".join(parts)


# ------------------------------------------------------------ whole set ---
def for_set(conn: sqlite3.Connection, s: dict) -> dict:
    """Every pair of consecutive placed tracks in a set."""
    filled = [(sl["idx"], sl["track_id"]) for sl in s["slots"] if sl["track_id"]]
    pairs = []
    for (ia, a), (ib, b) in zip(filled, filled[1:]):
        item = {"from_slot": ia, "to_slot": ib, "adjacent": ib == ia + 1}
        try:
            e = evaluate(conn, a, b)
            item.update({k: e[k] for k in ("a", "b", "score", "summary", "flags", "plan", "custom_plan")})
            item["user"] = e["user"]
        except ValueError as ex:
            item.update({"a": {"id": a}, "b": {"id": b}, "error": str(ex)})
        pairs.append(item)
    scored = [p["score"] for p in pairs if "score" in p]
    weakest = sorted((p for p in pairs if "score" in p), key=lambda p: p["score"])[:3]
    return {"pairs": pairs, "mean": round(float(np.mean(scored)), 1) if scored else None,
            "weakest": [(p["from_slot"], p["to_slot"]) for p in weakest]}


# ------------------------------------------------------------- mix mode ---
SAME_SONG_SIMILARITY = 0.98     # sound similarity at which two files are taken to be the same recording
DIRECTIONS = {"any": "any energy", "lift": "more energy", "hold": "about the same energy", "cool": "less energy"}


def tempo_change(a_bpm: float, b_bpm: float) -> tuple[float, str]:
    """Smallest % tempo change to play B at A's tempo, counting half and double time."""
    opts = [(b_bpm * m / a_bpm - 1) * 100 for m in (1, 2, 0.5)]
    i = int(np.argmin(np.abs(opts)))
    return float(opts[i]), ("", "B in double time", "B in half time")[i]


def _same_song(a: dict, b: dict) -> bool:
    norm = lambda x: re.sub(r"\s*[\(\[](original|extended)( mix)?[\)\]]\s*$", "", (x or "").strip().lower())  # noqa: E731
    return bool(a["title"]) and norm(a["title"]) == norm(b["title"]) and norm(a["artist"]) == norm(b["artist"])


def next_tracks(conn: sqlite3.Connection, a_id: int, *, limit: int = 12, direction: str = "any",
                max_tempo_change: float = 6.0, include_rated_low: bool = False, compatible_keys: bool = False) -> dict:
    """Mix mode: the tracks that mix best out of A, scored with the full transition rules.

    Every analysed track whose tempo is within max_tempo_change % of A's (half and double time count)
    and that fits the energy direction is scored as A → B, with its phrase-aligned default plan (or the
    plan you saved for that pair). Transitions you rated 1 or 2 stars are left out unless include_rated_low;
    with compatible_keys, so are pairs whose keys clash (unless you accepted the clash for that pair)."""
    if direction not in DIRECTIONS:
        raise ValueError("direction must be any, lift, hold or cool")
    if not 0 < max_tempo_change <= 20:
        raise ValueError("the tempo range must be between 0 and 20 %")
    ix = explorer.index(conn)
    if a_id not in ix.pos:
        raise ValueError(f"track {a_id} is not in the library")
    ra = ix.rows[ix.pos[a_id]]
    if not ra["analysed"] or not ra["bpm"]:
        raise ValueError(f"“{ra['title']}” is not analysed yet")
    A = deck(conn, ix, a_id)                               # fails early, with its reason, if A cannot be mixed
    low = {r[0] for r in conn.execute("SELECT b_id FROM transitions WHERE a_id=? AND rating <= 2", (a_id,))}
    skipped = {"tempo": 0, "energy": 0, "key": 0, "rated_low": 0, "not_analysed": 0, "same_song": 0}
    out = []
    for rb in ix.rows:
        if rb["id"] == a_id:
            continue
        # another copy of the same recording is not a mix
        if _same_song(ra, rb) or (ix.has_emb[A["i"]] and ix.has_emb[ix.pos[rb["id"]]]
                                  and float(ix.emb[A["i"]] @ ix.emb[ix.pos[rb["id"]]]) >= SAME_SONG_SIMILARITY):
            skipped["same_song"] += 1
            continue
        if not rb["analysed"] or not rb["bpm"]:
            skipped["not_analysed"] += 1
            continue
        pct, how = tempo_change(ra["bpm"], rb["bpm"])
        if abs(pct) > max_tempo_change:
            skipped["tempo"] += 1
            continue
        dE = (rb["energy"] - ra["energy"]) if rb["energy"] is not None and ra["energy"] is not None else 0.0
        if (direction == "lift" and dE < 0.3) or (direction == "cool" and dE > -0.3) or (direction == "hold" and abs(dE) > 0.8):
            skipped["energy"] += 1
            continue
        if rb["id"] in low and not include_rated_low:
            skipped["rated_low"] += 1
            continue
        try:
            e = evaluate(conn, a_id, rb["id"])
            B = deck(conn, ix, rb["id"])
        except ValueError:
            skipped["not_analysed"] += 1
            continue
        if compatible_keys and any(f["id"] == "harmonic_clash" and not f["accepted"] for f in e["flags"]):
            skipped["key"] += 1
            continue
        p = e["plan"]
        out.append({
            "b": e["b"], "score": e["score"], "summary": e["summary"], "plan": p, "custom_plan": e["custom_plan"],
            "cues": {"a_out": round(bar_time(A, p["out_bar"]), 3), "b_in": round(bar_time(B, p["in_bar"]), 3),
                     "a_out_bar": p["out_bar"] + 1, "b_in_bar": p["in_bar"] + 1, "bars": p["bars"]},
            "tempo_change": round(pct, 1), "tempo_note": how, "energy_change": round(dE, 1),
            "harmony": e["reasons"].get("harmony") or e["problems"].get("harmony"),
            "flags": [f for f in e["flags"] if not f["accepted"]],
            "rating": e["user"]["rating"], "note": e["user"]["note"],
        })
    out.sort(key=lambda x: -x["score"])
    return {"a": _brief(ra), "direction": direction, "max_tempo_change": max_tempo_change,
            "considered": len(out), "skipped": skipped, "suggestions": out[:limit]}


def save_mix_cues(conn: sqlite3.Connection, a_id: int, b_id: int) -> dict:
    """Put the pair's mix points on hot cues: 'Out → <B>' on A and 'In ← <A>' on B, each in its first
    empty pad (or nothing new, when a cue is already on that beat)."""
    from . import cues
    e = evaluate(conn, a_id, b_id)
    ix = explorer.index(conn)
    p = e["plan"]
    A, B = deck(conn, ix, a_id), deck(conn, ix, b_id)
    todo = ((a_id, bar_time(A, p["out_bar"]), f"Out → {e['b']['title'] or 'B'}", "orange", e["a"]),
            (b_id, bar_time(B, p["in_bar"]), f"In ← {e['a']['title'] or 'A'}", "aqua", e["b"]))
    for tid, _, _, _, info in todo:                         # check both before changing either
        hot = cues.state(conn, tid)["hot"]
        if len(hot) >= 8:
            raise ValueError(f"all 8 hot cue pads of “{info['title']}” are taken: free one in Track DNA")
    placed = []
    for tid, t, name, color, _ in todo:
        st = cues.state(conn, tid)
        at = cues.snap(cues.grid(conn, tid), t, "beat")
        same = next((h for h in st["hot"] if abs(h["start"] - at) < 0.05), None)
        if same is not None:
            placed.append({"track_id": tid, "pad": same["pad"], "start": same["start"], "name": same["name"], "existing": True})
            continue
        num = min(n for n in range(8) if n not in {h["num"] for h in st["hot"]})
        h = next(h for h in cues.set_cue(conn, tid, num, t, name=name[:40], color=color, snap_mode="beat")["hot"] if h["num"] == num)
        placed.append({"track_id": tid, "pad": h["pad"], "start": h["start"], "name": h["name"], "existing": False})
    return {"placed": placed}
