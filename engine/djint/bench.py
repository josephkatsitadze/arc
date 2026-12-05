"""Performance check on the real library (Phase 8): times the operations the UI waits on.
Read-only apart from the scratch exports it writes into a temporary folder."""
from __future__ import annotations

import platform
import statistics
import subprocess
import tempfile
import time
from pathlib import Path

from . import db, explorer, export, library, preview, sets, transitions


def _time(fn, n: int = 3) -> float:
    out = []
    for _ in range(n):
        t = time.perf_counter()
        fn()
        out.append(time.perf_counter() - t)
    return statistics.median(out)


def run() -> dict:
    res: dict = {"machine": platform.machine(), "macos": platform.mac_ver()[0]}
    try:
        res["cpu"] = subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True, text=True).stdout.strip()
    except Exception:
        pass
    with db.session() as c:
        res["tracks"] = c.execute("SELECT COUNT(*) FROM tracks").fetchone()[0]
        res["analysed"] = c.execute("SELECT COUNT(*) FROM track_analysis").fetchone()[0]
        t = {}
        t["library page (500 rows, sorted)"] = _time(lambda: library.list_tracks(c, sort="bpm", limit=500))
        t["library search"] = _time(lambda: library.list_tracks(c, q="deep", limit=500))
        t["explorer index"] = _time(lambda: explorer.index(c), 1)
        t["explorer filter query"] = _time(lambda: explorer.query(c, {"bpm": [120, 128], "energy": [5, 8]}))
        first = c.execute("SELECT track_id FROM track_analysis LIMIT 1").fetchone()[0]
        t["similarity search"] = _time(lambda: explorer.query(c, {"similar_to": first, "limit": 50}))
        s_id = c.execute("SELECT id FROM sets ORDER BY id LIMIT 1").fetchone()
        if s_id:
            s = sets.load(c, s_id[0])
            t["set transitions (all pairs)"] = _time(lambda: transitions.for_set(c, s), 1)
            filled = [x["track_id"] for x in s["slots"] if x["track_id"]]
            if len(filled) >= 2 and preview.available() is None:
                plan = transitions.evaluate(c, filled[0], filled[1])["plan"]
                key = time.time()
                t["transition preview render (uncached)"] = _time(
                    lambda: preview.render(c, filled[0], filled[1], plan, approach="blend", gain_b_db=-round((time.time() - key) % 3, 3) - 0.001, swap=None, master="a",
                                           stretch="keylock", pre_bars=8, post_bars=8, match_loudness=True), 1)
            with tempfile.TemporaryDirectory() as d:
                t["Rekordbox XML export (set, with cues)"] = _time(lambda: export.export_xml(c, [f"set:{s_id[0]}"], str(Path(d) / "x.xml")), 1)
                c.rollback()
    res["seconds"] = {k: round(v, 3) for k, v in t.items()}
    return res
