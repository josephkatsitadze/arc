"""Runs the analysis stages over the library in a process pool and stores results.

Three stages per track: 'analysis' (DSP measurements, analyzer.py), 'ml' (pretrained models,
ml.py; only when the models are installed) and 'quality' (is a lossless file really lossless, quality.py). Resumable and incremental: a stage re-runs only if
it has no result for its current version or the file changed (quick_hash). Cancel stops after
in-flight tracks finish.
"""
from __future__ import annotations

import json
import logging
import multiprocessing as mp
import os
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from dataclasses import asdict, dataclass

from .. import config, db, dna
from . import models
from .analyzer import ANALYSIS_VERSION
from .ml import ML_VERSION
from .quality import QUALITY_VERSION

log = logging.getLogger(__name__)
COLUMNS = [
    "seconds", "duration", "bpm", "bpm_raw", "bpm_confidence", "bpm_half", "bpm_double", "grid_jitter_ms", "grid_shift_ms",
    "grid_coverage", "tempo_stable", "tempo_drift", "first_beat", "downbeat_phase", "downbeat_confidence",
    "key", "key_strength", "key_confidence", "key_alt", "key_agreement", "lufs", "lra", "peak_db",
    "centroid_hz", "low_share", "high_share", "perc_ratio", "onset_rate", "kick_coverage", "pulse_clarity",
    "bass_fill", "swing", "swing_spread", "offbeat", "syncopation", "n_bars",
]
Q_COLUMNS = ["verdict", "confidence", "flags", "note", "cutoff_hz", "cliff_db", "above_db", "hf_db", "content_top_hz",
             "sample_rate", "bits_used", "seconds"]
ALL_STAGES = ("analysis", "ml", "quality")
ML_COLUMNS = [
    "seconds", "patches", "voice_mean", "voice_fraction", "voice_longest_s", "voice_female",
    "aggressive", "sad", "happy", "relaxed", "party", "dark_timbre", "dark_nsynth", "tonal",
    "danceability", "approachability", "engagement", "valence", "arousal",
]


def default_workers() -> int:
    return max(1, (os.cpu_count() or 4) - 2)


def _warm() -> None:
    # TensorFlow keeps its default thread pools: measured on the M2 Max, 10 workers with default
    # threads finish the model stage at ~1.3 s/track wall time; one thread each was ~2x slower
    os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "3")
    import essentia.standard  # noqa: F401
    import librosa  # noqa: F401


def _work(track_id: int, path: str, dsp: bool, ml: bool, q: dict | None = None) -> tuple[int, dict]:
    """Returns (track_id, {'dsp': (result, error), 'ml': ..., 'quality': ...}) for the stages asked."""
    out: dict = {}
    if q is not None:
        from . import quality
        try:
            res = quality.analyze(path, q.get("format"), q.get("bit_depth"), q.get("bitrate"))
            res["flags"] = ",".join(res.get("flags") or []) or None
            out["quality"] = (res, None)
        except Exception as ex:
            out["quality"] = (None, f"{type(ex).__name__}: {ex}")
    if dsp:
        from .analyzer import analyze
        try:
            out["dsp"] = (analyze(path, str(config.FEATURE_DIR / f"{track_id}.npz")), None)
        except Exception as ex:
            out["dsp"] = (None, f"{type(ex).__name__}: {ex}")
    if ml:
        import numpy as np
        from . import ml as mlmod
        try:
            t = time.time()
            res, arrays = mlmod.analyze(path)
            res["seconds"] = round(time.time() - t, 2)
            np.savez_compressed(config.FEATURE_DIR / f"{track_id}.ml.npz", **arrays)
            out["ml"] = (res, None)
        except Exception as ex:
            out["ml"] = (None, f"{type(ex).__name__}: {ex}")
    return track_id, out


@dataclass
class AnalysisProgress:
    state: str = "starting"  # starting | running | scoring | done | cancelled | error
    total: int = 0
    done: int = 0
    errors: int = 0
    workers: int = 0
    current: str = ""
    started_at: float | None = None
    finished_at: float | None = None
    avg_seconds: float | None = None
    message: str = ""

    def to_dict(self) -> dict:
        d = asdict(self)
        if self.started_at:
            el = (self.finished_at or time.time()) - self.started_at
            d["elapsed_s"] = round(el, 1)
            if self.done and self.state == "running":
                d["eta_s"] = round(el / self.done * (self.total - self.done))
        return d


def pending(conn, track_ids: list[int] | None = None, force: bool = False,
            stages: tuple[str, ...] = ALL_STAGES) -> list[tuple[int, str, bool, bool, dict | None]]:
    """[(track_id, path, needs_dsp, needs_ml, quality_args|None)] for tracks with at least one stage to run."""
    use_ml = "ml" in stages and models.available()
    q = """SELECT t.id, t.path,
                  (a.track_id IS NULL OR a.analysis_version != ? OR a.quick_hash IS NOT t.quick_hash) AS need_dsp,
                  (m.track_id IS NULL OR m.ml_version != ? OR m.quick_hash IS NOT t.quick_hash) AS need_ml,
                  (q.track_id IS NULL OR q.quality_version != ? OR q.quick_hash IS NOT t.quick_hash) AS need_q,
                  t.format, t.bit_depth, t.bitrate
           FROM tracks t
           LEFT JOIN track_analysis a ON a.track_id=t.id
           LEFT JOIN track_ml m ON m.track_id=t.id
           LEFT JOIN track_quality q ON q.track_id=t.id
           WHERE t.missing=0 AND t.scan_error IS NULL"""
    args: list = [ANALYSIS_VERSION, ML_VERSION, QUALITY_VERSION]
    if track_ids:
        q += f" AND t.id IN ({','.join('?' * len(track_ids))})"
        args += track_ids
    q += " ORDER BY t.id"
    out = []
    for tid, path, nd, nm, nq, fmt, bd, br in conn.execute(q, args):
        dsp = "analysis" in stages and (force or bool(nd))
        ml = use_ml and (force or bool(nm))
        qa = {"format": fmt, "bit_depth": bd, "bitrate": br} if "quality" in stages and (force or bool(nq)) else None
        if dsp or ml or qa is not None:
            out.append((tid, path, dsp, ml, qa))
    return out


class AnalysisRunner:
    def __init__(self, track_ids: list[int] | None = None, force: bool = False, workers: int | None = None,
                 stages: tuple[str, ...] = ALL_STAGES):
        self.track_ids, self.force, self.stages = track_ids, force, stages
        self.workers = workers or default_workers()
        self.progress = AnalysisProgress(workers=self.workers)
        self.cancel = threading.Event()

    def run(self) -> AnalysisProgress:
        p = self.progress
        p.started_at = time.time()
        conn = db.connect()
        try:
            self._run(conn)
        except Exception as ex:
            log.exception("analysis failed")
            p.state, p.message = "error", f"{type(ex).__name__}: {ex}"
        finally:
            p.finished_at = time.time()
            conn.close()
        return p

    def _run(self, conn) -> None:
        p = self.progress
        config.FEATURE_DIR.mkdir(parents=True, exist_ok=True)
        todo = pending(conn, self.track_ids, self.force, self.stages)
        p.total = len(todo)
        if todo:
            p.state = "running"
            names = {tid: path.rsplit("/", 1)[-1] for tid, path, *_ in todo}
            hashes = dict(conn.execute("SELECT id, quick_hash FROM tracks").fetchall())
            ctx = mp.get_context("spawn")
            secs = []
            with ProcessPoolExecutor(max_workers=min(self.workers, len(todo)), mp_context=ctx, initializer=_warm) as pool:
                it = iter(todo)
                running = {}

                def submit(item):
                    tid, path, dsp, ml, qa = item
                    for stage, on, ver in (("analysis", dsp, ANALYSIS_VERSION), ("ml", ml, ML_VERSION),
                                           ("quality", qa is not None, QUALITY_VERSION)):
                        if on:
                            conn.execute(
                                "INSERT INTO analysis_status(track_id, stage, status, engine_version, started_at) VALUES (?, ?, 'running', ?, datetime('now'))"
                                " ON CONFLICT(track_id, stage) DO UPDATE SET status='running', engine_version=excluded.engine_version, started_at=datetime('now'), error=NULL",
                                (tid, stage, ver))
                    running[pool.submit(_work, tid, path, dsp, ml, qa)] = tid

                for _ in range(min(self.workers * 2, len(todo))):
                    submit(next(it))
                conn.commit()
                while running:
                    finished, _ = wait(running, return_when=FIRST_COMPLETED)
                    for fut in finished:
                        running.pop(fut)
                        tid, out = fut.result()
                        p.done += 1
                        p.current = names.get(tid, "")
                        failed = False
                        for stage, key in (("analysis", "dsp"), ("ml", "ml"), ("quality", "quality")):
                            if key not in out:
                                continue
                            res, err = out[key]
                            if err:
                                failed = True
                                log.warning("%s failed for %s: %s", stage, names.get(tid), err)
                                conn.execute("UPDATE analysis_status SET status='error', error=?, finished_at=datetime('now') WHERE track_id=? AND stage=?", (err, tid, stage))
                                continue
                            if stage != "quality":
                                secs.append(res["seconds"])
                            if stage == "quality":
                                conn.execute(
                                    f"INSERT OR REPLACE INTO track_quality(track_id, quality_version, quick_hash, {', '.join(Q_COLUMNS)})"
                                    f" VALUES (?, ?, ?, {', '.join('?' * len(Q_COLUMNS))})",
                                    (tid, QUALITY_VERSION, hashes.get(tid), *[res.get(c) for c in Q_COLUMNS]))
                            elif stage == "analysis":
                                vals = [res.get(c) for c in COLUMNS]
                                conn.execute(
                                    f"INSERT OR REPLACE INTO track_analysis(track_id, analysis_version, quick_hash, {', '.join(COLUMNS)})"
                                    f" VALUES (?, ?, ?, {', '.join('?' * len(COLUMNS))})",
                                    (tid, ANALYSIS_VERSION, hashes.get(tid), *vals))
                            else:
                                vals = [res.get(c) for c in ML_COLUMNS]
                                conn.execute(
                                    f"INSERT OR REPLACE INTO track_ml(track_id, ml_version, quick_hash, moodtheme_json, styles_json, {', '.join(ML_COLUMNS)})"
                                    f" VALUES (?, ?, ?, ?, ?, {', '.join('?' * len(ML_COLUMNS))})",
                                    (tid, ML_VERSION, hashes.get(tid), json.dumps(res["moodtheme"]), json.dumps(res["styles"]), *vals))
                            conn.execute("UPDATE analysis_status SET status='done', finished_at=datetime('now') WHERE track_id=? AND stage=?", (tid, stage))
                        if failed:
                            p.errors += 1
                        if secs:
                            p.avg_seconds = round(sum(secs) / p.done, 1)
                        if not self.cancel.is_set():
                            nxt = next(it, None)
                            if nxt:
                                submit(nxt)
                    conn.commit()
            conn.execute("UPDATE analysis_status SET status='pending' WHERE status='running'")
            conn.commit()
        if self.cancel.is_set():
            p.state = "cancelled"
        else:
            p.state = "scoring"
        dna.rescore_all(conn)  # calibrate against the library and score every track (seconds)
        if p.state != "cancelled":
            p.state = "done"
        p.current = ""
