"""Library intelligence: combined filters, explained similarity, library map, overlooked tracks,
near-duplicates. Works on an in-memory index of the whole library (rebuilt when the data changes;
about half a second for 1,000 tracks), so every filter can be combined freely.
"""
from __future__ import annotations

import contextlib
import json
import logging
import re
import sqlite3
import threading
import warnings
from dataclasses import dataclass, field

import numpy as np

from . import config
from .analysis.keys import relation
from .mood import AXES, AXIS_LABELS

log = logging.getLogger(__name__)
AXIS_NAMES = list(AXES)
GROOVE_FEATURES = ["swing", "syncopation", "offbeat", "kick_coverage", "pulse_clarity", "perc_ratio", "onset_rate", "bass_fill"]
ASPECTS = {
    "sound": "Sound (timbre & production, audio embedding)",
    "mood": "Mood (the 13 emotional axes)",
    "groove": "Groove (swing, syncopation, kick, percussion)",
    "energy": "Energy & drive",
    "harmony": "Key compatibility",
    "tempo": "Tempo",
}
DEFAULT_WEIGHTS = {"sound": 0.4, "mood": 0.2, "groove": 0.2, "energy": 0.1, "harmony": 0.05, "tempo": 0.05}
KEY_SCORE = {"same": 1.0, "relative": 0.85, "fifth": 0.8, "parallel": 0.5, "other": 0.0}


@dataclass
class Index:
    signature: tuple
    ids: np.ndarray
    rows: list[dict]
    pos: dict[int, int]
    emb: np.ndarray | None          # standardised, unit-norm sound embeddings (NaN rows: none)
    has_emb: np.ndarray
    moods: np.ndarray               # n x 13, NaN where unknown
    groove: np.ndarray              # n x len(GROOVE_FEATURES), library percentiles
    extra: dict = field(default_factory=dict)


_lock = threading.Lock()
_map_lock = threading.Lock()
_index: Index | None = None


def _signature(conn: sqlite3.Connection) -> tuple:
    q = """SELECT (SELECT COUNT(*) FROM tracks), (SELECT MAX(id) FROM tracks),
                  (SELECT COUNT(*) || MAX(analyzed_at) FROM track_analysis),
                  (SELECT COUNT(*) || MAX(analysed_at) FROM track_ml),
                  (SELECT COUNT(*) || MAX(computed_at) FROM track_dna),
                  (SELECT COUNT(*) || MAX(updated_at) FROM analysis_overrides),
                  (SELECT COUNT(*) || MAX(updated_at) FROM metadata_overrides),
                  (SELECT COUNT(*) FROM track_tags), (SELECT COUNT(*) FROM tags),
                  (SELECT COUNT(*) || MAX(updated_at) FROM track_user),
                  (SELECT COUNT(*) FROM crate_tracks), (SELECT SUM(missing) FROM tracks)"""
    return tuple(conn.execute(q).fetchone())


def _ranks(col: np.ndarray) -> np.ndarray:
    from scipy.stats import rankdata
    out = np.full(len(col), np.nan)
    ok = ~np.isnan(col)
    if ok.sum() > 1:
        out[ok] = (rankdata(col[ok]) - 1) / (ok.sum() - 1)
    return out


def index(conn: sqlite3.Connection) -> Index:
    global _index
    sig = _signature(conn)
    with _lock:
        if _index is not None and _index.signature == sig:
            return _index
        _index = _build(conn, sig)
        return _index


def _build(conn: sqlite3.Connection, sig: tuple) -> Index:
    rows = [dict(r) for r in conn.execute("""
        SELECT f.id, f.e_title AS title, f.e_artist AS artist, f.e_album AS album, f.e_genre AS genre,
               f.e_label AS label, f.duration, f.date_added, f.artwork_id, f.format, f.missing, f.rel_path,
               f.bpm, f.key, f.energy, f.drive, f.bpm_confidence, f.key_confidence, f.analysed, f.tag_bpm, f.tag_key,
               d.groove_json, d.texture_json, d.mood_json, d.vocal_json, d.style_json, d.vocal_class, d.style_primary,
               a.swing, a.syncopation, a.offbeat, a.kick_coverage, a.pulse_clarity, a.perc_ratio, a.onset_rate, a.bass_fill,
               u.rating, COALESCE(u.opened_count, 0) AS opened_count, u.last_opened_at,
               m.track_id IS NOT NULL AS has_ml
        FROM track_full f
        LEFT JOIN track_dna d ON d.track_id=f.id
        LEFT JOIN track_analysis a ON a.track_id=f.id
        LEFT JOIN track_ml m ON m.track_id=f.id
        LEFT JOIN track_user u ON u.track_id=f.id
        WHERE f.missing=0
        ORDER BY f.id""")]
    tags: dict[int, list[int]] = {}
    for tid, tag in conn.execute("SELECT track_id, tag_id FROM track_tags"):
        tags.setdefault(tid, []).append(tag)
    crates: dict[int, list[int]] = {}
    for tid, cid in conn.execute("SELECT track_id, crate_id FROM crate_tracks"):
        crates.setdefault(tid, []).append(cid)
    ovr: dict[int, dict[str, str]] = {}
    for tid, f, v in conn.execute("SELECT track_id, field, value FROM analysis_overrides"):
        ovr.setdefault(tid, {})[f] = v

    n = len(rows)
    moods = np.full((n, len(AXIS_NAMES)), np.nan)
    for i, r in enumerate(rows):
        g = json.loads(r.pop("groove_json") or "null") or {}
        t = json.loads(r.pop("texture_json") or "null") or {}
        md = json.loads(r.pop("mood_json") or "null") or {}
        vj = json.loads(r.pop("vocal_json") or "null")
        sj = json.loads(r.pop("style_json") or "null")
        o = ovr.get(r["id"], {})
        if not r["title"]:  # untagged file: show its file name, as the Library does
            r["title"] = (r["rel_path"] or "").rsplit("/", 1)[-1].rsplit(".", 1)[0] or None
        r["groove_labels"] = [x["label"] for x in g.get("labels", [])]
        r["texture_labels"] = [x["label"] for x in t.get("labels", [])]
        r["moods"] = {}
        for j, ax in enumerate(AXIS_NAMES):
            v = o.get(f"mood:{ax}")
            v = float(v) if v is not None else (md.get(ax) or {}).get("value")
            if v is not None:
                moods[i, j] = v
                r["moods"][ax] = v
        r["vocal_class"] = o.get("vocal", r["vocal_class"])
        r["vocal_fraction"] = vj.get("fraction") if vj else None
        r["style_primary"] = o.get("style", r["style_primary"])
        r["styles"] = ([r["style_primary"]] if "style" in o else []) + \
                      [c["style"] for c in (sj or {}).get("candidates", []) if c["p"] >= 0.08]
        r["tags"] = tags.get(r["id"], [])
        r["crates"] = crates.get(r["id"], [])
        r["has_ml"] = bool(r["has_ml"])

    groove = np.column_stack([_ranks(np.array([np.nan if r[f] is None else r[f] for r in rows], float))
                              for f in GROOVE_FEATURES]) if n else np.zeros((0, len(GROOVE_FEATURES)))
    for r in rows:
        for f in GROOVE_FEATURES:
            r.pop(f, None)

    ids = np.array([r["id"] for r in rows], int)
    emb = np.full((n, 1280), np.nan, np.float32)
    has = np.zeros(n, bool)
    for i, r in enumerate(rows):
        if not r["has_ml"]:
            continue
        try:
            z = np.load(config.FEATURE_DIR / f"{r['id']}.ml.npz")
            emb[i] = z["emb_mean"]
            has[i] = True
        except Exception:
            pass
    if has.sum() > 1:
        mu, sd = emb[has].mean(0), emb[has].std(0) + 1e-6
        emb[has] = (emb[has] - mu) / sd
        emb[has] /= np.linalg.norm(emb[has], axis=1, keepdims=True)
    log.info("explorer index built: %d tracks, %d with embeddings", n, has.sum())
    return Index(sig, ids, rows, {int(t): i for i, t in enumerate(ids)}, emb, has, moods, groove)


@contextlib.contextmanager
def _quiet():
    """Rows with no mood/groove data give all-NaN slices; that is expected, not worth a warning."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        yield


# ------------------------------------------------------------------ similarity ---
def similarity(ix: Index, seed_id: int, weights: dict[str, float] | None = None,
               candidates: np.ndarray | None = None) -> tuple[np.ndarray, dict[str, np.ndarray], dict]:
    """Score every track against the seed. Each aspect is turned into a library-relative 0-1 score
    (1 = the closest track in the library on that aspect); the total is their weighted mean over
    the aspects that are available for both tracks. Returns (total, per-aspect, info)."""
    w = {**DEFAULT_WEIGHTS, **(weights or {})}
    s = ix.pos[seed_id]
    n = len(ix.rows)
    raw: dict[str, np.ndarray] = {}
    if ix.has_emb[s] and w.get("sound", 0) > 0:
        cos = ix.emb @ ix.emb[s]
        raw["sound"] = np.where(ix.has_emb, cos, np.nan)
    if w.get("mood", 0) > 0 and not np.isnan(ix.moods[s]).all():
        with np.errstate(all="ignore"), _quiet():
            d = np.sqrt(np.nanmean((ix.moods - ix.moods[s]) ** 2, axis=1))
        raw["mood"] = -d
    if w.get("groove", 0) > 0 and not np.isnan(ix.groove[s]).all():
        with np.errstate(all="ignore"), _quiet():
            raw["groove"] = -np.sqrt(np.nanmean((ix.groove - ix.groove[s]) ** 2, axis=1))
    seed = ix.rows[s]
    if w.get("energy", 0) > 0 and seed["energy"] is not None:
        e = np.array([np.nan if r["energy"] is None else r["energy"] for r in ix.rows])
        dr = np.array([np.nan if r["drive"] is None else r["drive"] for r in ix.rows])
        raw["energy"] = -(np.abs(e - seed["energy"]) + np.nan_to_num(np.abs(dr - (seed["drive"] or np.nan)), nan=0))
    if w.get("harmony", 0) > 0 and seed["key"]:
        raw["harmony"] = np.array([KEY_SCORE[relation(seed["key"], r["key"])] if r["key"] else np.nan for r in ix.rows])
    if w.get("tempo", 0) > 0 and seed["bpm"]:
        b = np.array([np.nan if r["bpm"] is None else r["bpm"] for r in ix.rows])
        raw["tempo"] = -np.minimum(np.abs(b - seed["bpm"]), np.minimum(np.abs(b * 2 - seed["bpm"]), np.abs(b / 2 - seed["bpm"])) + 2)

    per: dict[str, np.ndarray] = {}
    for k, v in raw.items():
        v = v.astype(float).copy()
        v[s] = np.nan
        per[k] = v if k == "harmony" else _ranks(v)  # harmony is already an absolute 0-1 score
    tot = np.zeros(n)
    wsum = np.zeros(n)
    for k, v in per.items():
        ok = ~np.isnan(v)
        tot[ok] += w[k] * v[ok]
        wsum[ok] += w[k]
    total = np.where(wsum > 0, tot / np.maximum(wsum, 1e-9), np.nan)
    total[s] = np.nan
    info = {"weights": {k: w[k] for k in per}, "missing_aspects": [k for k in w if w[k] > 0 and k not in per]}
    return total, per, info


def explain(ix: Index, seed_id: int, i: int, per: dict[str, np.ndarray]) -> list[str]:
    seed, r = ix.rows[ix.pos[seed_id]], ix.rows[i]
    out = []
    for k, v in sorted(per.items(), key=lambda kv: -(kv[1][i] if not np.isnan(kv[1][i]) else -1)):
        x = v[i]
        if np.isnan(x):
            continue
        if k == "sound":
            out.append(f"sound closer than {x:.0%} of your library")
        elif k == "mood":
            close = [AXIS_LABELS[a] for a in AXIS_NAMES
                     if a in seed["moods"] and a in r["moods"] and abs(seed["moods"][a] - r["moods"][a]) <= 1.5
                     and max(seed["moods"][a], r["moods"][a]) >= 6.5]
            out.append(f"mood closer than {x:.0%}" + (f" (both high on {', '.join(close[:3]).lower()})" if close else ""))
        elif k == "groove":
            out.append(f"groove closer than {x:.0%}")
        elif k == "energy" and r["energy"] is not None:
            out.append(f"energy {r['energy']:.1f} / drive {r['drive'] or 0:.1f} vs {seed['energy']:.1f} / {seed['drive'] or 0:.1f}")
        elif k == "harmony" and r["key"]:
            out.append(f"key {r['key']} is {relation(seed['key'], r['key'])} to {seed['key']}")
        elif k == "tempo" and r["bpm"]:
            out.append(f"{r['bpm']:.1f} BPM vs {seed['bpm']:.1f}")
    return out


# ----------------------------------------------------------------------- query ---
def _in(v, rng) -> bool:
    return v is not None and (rng[0] is None or v >= rng[0]) and (rng[1] is None or v <= rng[1])


def _match(r: dict, q: dict) -> bool:
    if q.get("text"):
        hay = " ".join(str(r.get(k) or "") for k in ("title", "artist", "album", "genre", "label", "rel_path")).lower()
        if not all(t in hay for t in q["text"].lower().split()):
            return False
    if q.get("analysed_only") and not r["analysed"]:
        return False
    if q.get("bpm"):
        lo, hi = q["bpm"]
        b = r["bpm"]
        if b is None:
            return False
        ok = _in(b, (lo, hi)) or (q.get("bpm_halfdouble") and (_in(b * 2, (lo, hi)) or _in(b / 2, (lo, hi))))
        if not ok:
            return False
    if q.get("keys") and r["key"] not in q["keys"]:
        return False
    if q.get("key_compatible"):
        if not r["key"] or relation(q["key_compatible"], r["key"]) not in ("same", "relative", "fifth"):
            return False
    for f in ("energy", "drive"):
        if q.get(f) and not _in(r[f], q[f]):
            return False
    if q.get("duration") and not _in(r["duration"], q["duration"]):
        return False
    for ax, rng in (q.get("moods") or {}).items():
        if not _in(r["moods"].get(ax), rng):
            return False
    if q.get("genres"):
        g = (r["genre"] or "").lower()
        if not any(x.lower() in g for x in q["genres"]):
            return False
    if q.get("styles") and not any(s in r["styles"] for s in q["styles"]):
        return False
    if q.get("groove") and not all(x in r["groove_labels"] for x in q["groove"]):
        return False
    if q.get("texture") and not all(x in r["texture_labels"] for x in q["texture"]):
        return False
    if q.get("vocal") and r["vocal_class"] not in q["vocal"]:
        return False
    if q.get("tags_all") and not set(q["tags_all"]) <= set(r["tags"]):
        return False
    if q.get("tags_any") and not set(q["tags_any"]) & set(r["tags"]):
        return False
    if q.get("tags_none") and set(q["tags_none"]) & set(r["tags"]):
        return False
    if q.get("crate") and q["crate"] not in r["crates"]:
        return False
    if q.get("rating_min") and (r["rating"] or 0) < q["rating_min"]:
        return False
    return True


SORT_KEYS = {"energy", "drive", "bpm", "date_added", "duration", "title", "artist", "key", "rating"}


def query(conn: sqlite3.Connection, q: dict) -> dict:
    ix = index(conn)
    keep = [i for i, r in enumerate(ix.rows) if _match(r, q)]
    sort = q.get("sort") or ("similarity" if q.get("similar_to") else "artist")
    desc = bool(q.get("desc", sort in ("similarity", "date_added", "energy", "drive", "rating")))
    sim = per = info = None
    seed = q.get("similar_to")
    if seed is not None and seed in ix.pos:
        sim, per, info = similarity(ix, seed, q.get("weights"))
        keep = [i for i in keep if not np.isnan(sim[i])]
    if sort == "similarity" and sim is not None:
        keep.sort(key=lambda i: sim[i], reverse=desc)
    elif sort in SORT_KEYS or sort.startswith("mood:"):
        def k(i):
            r = ix.rows[i]
            v = r["moods"].get(sort[5:]) if sort.startswith("mood:") else r.get(sort)
            if isinstance(v, str):
                v = v.lower()
            return (v is None, v if not desc or v is None or isinstance(v, str) else -v)
        if desc and sort in ("title", "artist", "date_added", "key"):
            keep.sort(key=lambda i: (ix.rows[i].get(sort) is None, ix.rows[i].get(sort) or ""), reverse=False)
            keep.reverse()
            keep.sort(key=lambda i: ix.rows[i].get(sort) is None)
        else:
            keep.sort(key=k)
    limit = int(q.get("limit") or 2000)
    out = []
    for i in keep[:limit]:
        r = dict(ix.rows[i])
        if sim is not None:
            r["similarity"] = round(float(sim[i]), 4)
            r["aspects"] = {k: (None if np.isnan(v[i]) else round(float(v[i]), 3)) for k, v in per.items()}
            r["why"] = explain(ix, seed, i, per)
        out.append(r)
    res = {"total": len(keep), "tracks": out, "with_models": int(ix.has_emb.sum()), "library": len(ix.rows)}
    if info:
        res["similarity"] = {**info, "seed": seed, "aspect_labels": ASPECTS}
    return res


def facets(conn: sqlite3.Connection) -> dict:
    """Values available for the filter controls, with counts."""
    ix = index(conn)
    from collections import Counter
    c = {k: Counter() for k in ("groove", "texture", "vocal", "styles", "genres", "keys")}
    for r in ix.rows:
        c["groove"].update(r["groove_labels"])
        c["texture"].update(r["texture_labels"])
        if r["vocal_class"]:
            c["vocal"][r["vocal_class"]] += 1
        if r["style_primary"]:
            c["styles"][r["style_primary"]] += 1
        for g in re.split(r"[;,/]", r["genre"] or ""):
            if g.strip():
                c["genres"][g.strip()] += 1
        if r["key"]:
            c["keys"][r["key"]] += 1
    bpms = [r["bpm"] for r in ix.rows if r["bpm"]]
    durs = [r["duration"] for r in ix.rows if r["duration"]]
    return {
        **{k: [{"value": v, "count": n} for v, n in cnt.most_common()] for k, cnt in c.items()},
        "axes": [{"id": a, "label": AXIS_LABELS[a]} for a in AXIS_NAMES],
        "aspects": [{"id": k, "label": v, "default": DEFAULT_WEIGHTS[k]} for k, v in ASPECTS.items()],
        "bpm_range": [min(bpms), max(bpms)] if bpms else None,
        "duration_range": [min(durs), max(durs)] if durs else None,
        "library": len(ix.rows), "with_models": int(ix.has_emb.sum()),
        "with_mood": int((~np.isnan(ix.moods).all(1)).sum()),
    }


# ------------------------------------------------------------------------- map ---
def _umap_xy(X: np.ndarray) -> np.ndarray:
    """Runs in a separate process: UMAP's numba parallel layer is not thread-safe, and a crash
    there must not take the engine down."""
    import warnings
    warnings.filterwarnings("ignore")
    import umap
    return umap.UMAP(n_neighbors=15, min_dist=0.15, random_state=42, compatibility_layout=True).fit_transform(X)


def library_map(conn: sqlite3.Connection, recompute: bool = False) -> dict:
    """2-D map of the library: UMAP over sound embedding (PCA-reduced), mood axes, groove,
    energy and drive. Nearby points share musical DNA; the axes themselves have no meaning."""
    ix = index(conn)
    key = "library_map"
    sig = json.dumps([int(ix.has_emb.sum()), int((~np.isnan(ix.moods).all(1)).sum()), len(ix.rows)])

    eligible = int((ix.has_emb & ~np.isnan(ix.moods).all(1)).sum())

    def cached(allow_stale: bool):
        row = conn.execute("SELECT data FROM calibration WHERE name=?", (key,)).fetchone()
        if row:
            d = json.loads(row[0])
            # While analysis is adding tracks the signature changes constantly; recomputing on every
            # visit would leave the map blank. Serve the last map until the library grew by >10 %
            # and say how many tracks are missing from it.
            if d.get("sig") == sig or (allow_stale and len(d["ids"]) >= 0.9 * eligible):
                return _map_payload(ix, d, eligible)
        return None

    if not recompute and (hit := cached(True)):
        return hit
    with _map_lock:  # one computation at a time; a second request gets the fresh result
        if not recompute and (hit := cached(True)) is not None:
            return hit
        ok = ix.has_emb & ~np.isnan(ix.moods).all(1)
        idx = np.where(ok)[0]
        if len(idx) < 20:
            return {"points": [], "message": "The map needs at least 20 tracks with model analysis."}
        from sklearn.decomposition import PCA
        E = PCA(n_components=min(24, len(idx) - 1), random_state=0).fit_transform(ix.emb[idx])
        E /= E[:, :1].std() + 1e-9
        with np.errstate(all="ignore"):
            M = np.nan_to_num((ix.moods[idx] - np.nanmean(ix.moods[idx], 0)) / (np.nanstd(ix.moods[idx], 0) + 1e-9))
        G = np.nan_to_num((ix.groove[idx] - 0.5) / 0.29)
        ED = np.array([[r["energy"] or 5.5, r["drive"] or 5.5] for r in (ix.rows[i] for i in idx)])
        ED = (ED - 5.5) / 2.6
        X = np.hstack([E * 1.0, M * 0.6, G * 0.5, ED * 0.8]).astype(np.float32)
        import multiprocessing as mp
        from concurrent.futures import ProcessPoolExecutor
        with ProcessPoolExecutor(max_workers=1, mp_context=mp.get_context("spawn")) as pool:
            xy = pool.submit(_umap_xy, X).result(timeout=600)
        xy = (xy - xy.min(0)) / (xy.max(0) - xy.min(0) + 1e-9)
        d = {"sig": sig, "ids": ix.ids[idx].tolist(), "xy": np.round(xy, 4).tolist()}
        conn.execute("INSERT INTO calibration(name, data) VALUES (?, ?) ON CONFLICT(name) DO UPDATE SET data=excluded.data",
                     (key, json.dumps(d)))
        conn.commit()
        return _map_payload(ix, d, eligible)


def _map_payload(ix: Index, d: dict, eligible: int) -> dict:
    pts = []
    for tid, (x, y) in zip(d["ids"], d["xy"]):
        i = ix.pos.get(tid)
        if i is None:
            continue
        r = ix.rows[i]
        pts.append({"id": tid, "x": x, "y": y, "title": r["title"], "artist": r["artist"], "bpm": r["bpm"],
                    "key": r["key"], "energy": r["energy"], "drive": r["drive"], "style": r["style_primary"],
                    "vocal": r["vocal_class"], "moods": r["moods"], "artwork_id": r["artwork_id"]})
    return {"points": pts, "missing": max(0, eligible - len(pts)), "basis": "UMAP projection of sound embedding (PCA 24), 13 mood axes, groove and "
                                    "energy/drive. Closeness is meaningful; the x and y directions are not."}


# ------------------------------------------------------------------- overlooked ---
def overlooked(conn: sqlite3.Connection, limit: int = 60) -> dict:
    """Tracks you have not touched in this app, in three honest groups. Play history is not
    available yet (Rekordbox import is Phase 8), so 'touched' means opened, rated, tagged or crated
    here."""
    ix = index(conn)
    n = len(ix.rows)
    touched = np.array([bool(r["opened_count"] or r["rating"] is not None or r["tags"] or r["crates"]) for r in ix.rows])
    loved = np.array([(r["rating"] or 0) >= 4 or bool(r["crates"]) or bool(r["tags"]) for r in ix.rows])
    out: dict = {"touched": int(touched.sum()), "loved": int(loved.sum()), "groups": []}

    # 1. sounds like your favourites
    if loved.sum() and ix.has_emb.any():
        L = np.where(loved & ix.has_emb)[0]
        if len(L):
            S = ix.emb @ ix.emb[L].T  # n x |L|
            S[~ix.has_emb] = np.nan
            best = np.nanmax(S, axis=1)
            which = np.nanargmax(np.nan_to_num(S, nan=-9), axis=1)
            cand = [i for i in np.argsort(-np.nan_to_num(best, nan=-9)) if not touched[i] and ix.has_emb[i]][:limit]
            out["groups"].append({
                "id": "like_favourites", "title": "Sounds like your favourites, never opened",
                "basis": "closest in sound to a track you rated 4–5★, tagged or put in a crate",
                "tracks": [{**_brief(ix.rows[i]), "because": f"sounds like {ix.rows[L[which[i]]]['artist']} – {ix.rows[L[which[i]]]['title']}",
                            "score": round(float(best[i]), 3)} for i in cand]})
    else:
        out["groups"].append({"id": "like_favourites", "title": "Sounds like your favourites, never opened",
                              "basis": "Rate a few tracks 4–5★, tag them or put them in a crate to enable this.",
                              "tracks": []})

    # 2. forgotten: oldest additions never touched
    old = sorted((i for i in range(n) if not touched[i]), key=lambda i: ix.rows[i]["date_added"] or "")[:limit]
    out["groups"].append({"id": "forgotten", "title": "Added longest ago, never touched here",
                          "basis": "date added to the library; never opened, rated, tagged or crated in this app",
                          "tracks": [{**_brief(ix.rows[i]), "because": f"added {(ix.rows[i]['date_added'] or '')[:10]}"} for i in old]})

    # 3. outliers: few close neighbours in sound - easy to forget because nothing sits next to them
    if ix.has_emb.sum() > 10:
        E = ix.emb[ix.has_emb]
        S = E @ E.T
        np.fill_diagonal(S, -1)
        k = min(5, len(E) - 1)
        knn = np.sort(S, axis=1)[:, -k:].mean(1)
        hid = np.where(ix.has_emb)[0]
        order = [hid[j] for j in np.argsort(knn) if not touched[hid[j]]][:limit]
        pct = _ranks(knn)
        out["groups"].append({
            "id": "outliers", "title": "Unusual in your library",
            "basis": "fewest close neighbours in sound (mean similarity to its 5 nearest tracks); useful as a contrast "
                     "or a set's surprise moment, and easy to overlook because nothing else sits near it",
            "tracks": [{**_brief(ix.rows[i]), "because": f"more isolated than {1 - pct[list(hid).index(i)]:.0%} of tracks"}
                       for i in order]})
    out["note"] = "Play counts are not used yet: Rekordbox history import comes with the Rekordbox phase."
    return out


def _brief(r: dict) -> dict:
    return {k: r.get(k) for k in ("id", "title", "artist", "bpm", "key", "energy", "drive", "artwork_id",
                                  "style_primary", "vocal_class", "date_added", "duration")}


# ------------------------------------------------------------- near-duplicates ---
_VERSION_RE = re.compile(r"\s*[\(\[][^\)\]]*(mix|edit|version|remaster|dub|rework|extended|original|radio|vip)[^\)\]]*[\)\]]", re.I)


def _stem(s: str | None) -> str:
    s = _VERSION_RE.sub("", s or "")
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def near_duplicates(conn: sqlite3.Connection) -> dict:
    """Beyond Phase 2's exact duplicates:
    * versions   - same artist and title once mix/edit/remaster suffixes are removed
    * same audio - nearly identical sound embedding (cosine >= 0.985 after standardising), same BPM
                   (within 0.3) and same or relative key: the same recording under different names,
                   or another encode of it."""
    ix = index(conn)
    groups = []
    seen_pairs = set()
    buckets: dict[str, list[int]] = {}
    for i, r in enumerate(ix.rows):
        if r["title"]:
            buckets.setdefault(f"{_stem(r['artist'])}|{_stem(r['title'])}", []).append(i)
    for members in buckets.values():
        if len(members) > 1:
            g = {"kind": "versions", "basis": "same artist and title without mix/edit suffix",
                 "tracks": [_brief(ix.rows[i]) | {"path": ix.rows[i]["rel_path"]} for i in members]}
            # The name match is only a hint: when the audio has been analysed, say how alike it is.
            e = [i for i in members if ix.has_emb[i]]
            if len(e) > 1:
                sim = float(np.min(ix.emb[e] @ ix.emb[e].T))
                g["similarity"] = round(sim, 4)
                titles = {(ix.rows[i]["title"] or "").strip().lower() for i in members}
                g["verdict"] = ("same recording" if sim >= 0.985
                                else "different mixes" if len(titles) > 1  # a remix is meant to sound different
                                else "same title, slightly different audio (another master or edit?)" if sim >= 0.8
                                else "same title, different audio: probably different tracks")
            groups.append(g)
            seen_pairs |= {(a, b) for a in members for b in members}
    if ix.has_emb.sum() > 1:
        hid = np.where(ix.has_emb)[0]
        S = ix.emb[hid] @ ix.emb[hid].T
        a_idx, b_idx = np.where(np.triu(S, 1) >= 0.985)
        for a, b in zip(hid[a_idx], hid[b_idx]):
            ra, rb = ix.rows[a], ix.rows[b]
            if (a, b) in seen_pairs:
                continue
            if ra["bpm"] and rb["bpm"] and abs(ra["bpm"] - rb["bpm"]) > 0.3:
                continue
            if ra["key"] and rb["key"] and relation(ra["key"], rb["key"]) not in ("same", "relative"):
                continue
            groups.append({"kind": "same audio", "similarity": round(float(ix.emb[a] @ ix.emb[b]), 4),
                           "basis": "near-identical sound embedding, same tempo and key",
                           "tracks": [_brief(ra) | {"path": ra["rel_path"]}, _brief(rb) | {"path": rb["rel_path"]}]})
    return {"groups": groups, "count": len(groups)}
