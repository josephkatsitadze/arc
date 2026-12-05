"""CLI:  python -m djint serve | add <folder> | scan | analyse [--limit N] [--force] | rescore | validate | stats
               | duplicates | models [status|download|verify]"""
from __future__ import annotations

import json
import sys
import time

from . import config, db, library, logs
from .scanner import Scanner


def main(argv: list[str]) -> int:
    cmd = argv[0] if argv else "serve"
    if cmd == "serve":
        from .server import main as serve
        serve()
        return 0
    if cmd == "models":
        from .analysis import models
        sub = argv[1] if len(argv) > 1 else "status"
        if sub == "download":
            print(f"Downloading the Essentia models from {models.BASE} into {models.MODEL_DIR}")
            print("Only the model files are fetched; nothing about your library is sent. Licence: CC BY-NC-SA 4.0.")
            models.download()
            sub = "verify"
        if sub == "verify":
            bad = models.verify()
            for f, problem in bad.items():
                print(f"  {problem}: {f}")
            print("all model files present and checksums match" if not bad else f"{len(bad)} problem(s)")
            return 0 if not bad else 1
        if sub == "status":
            miss = models.missing()
            print(f"{models.MODEL_DIR}: {'ready' if models.available() else f'{len(miss)} file(s) missing'}")
            return 0
        print(__doc__)
        return 2
    logs.setup()
    config.ensure_dirs()
    db.migrate()
    if cmd == "add":
        with db.session() as c:
            c.execute("INSERT OR IGNORE INTO library_folders(path) VALUES (?)", (argv[1].rstrip("/"),))
        return 0
    if cmd == "scan":
        t = time.time()
        p = Scanner().run()
        print(json.dumps(p.to_dict(), indent=2))
        print(f"{time.time() - t:.1f}s")
        return 0 if p.state == "done" else 1
    if cmd in ("analyse", "analyze"):
        from .analysis.runner import AnalysisRunner, pending
        limit = int(argv[argv.index("--limit") + 1]) if "--limit" in argv else None
        force = "--force" in argv
        ids = None
        if limit:
            with db.session() as c:
                ids = [tid for tid, *_ in pending(c, None, force)][:limit]
        r = AnalysisRunner(ids, force)
        t = time.time()
        import threading
        th = threading.Thread(target=r.run)
        th.start()
        while th.is_alive():
            th.join(5)
            d = r.progress.to_dict()
            print(f"  {d['state']} {d['done']}/{d['total']} errors {d['errors']} avg {d.get('avg_seconds')}s/track eta {d.get('eta_s')}s", flush=True)
        print(f"{time.time() - t:.1f}s total, {r.workers} workers")
        return 0
    if cmd == "rescore":
        from . import dna
        with db.session() as c:
            print(dna.rescore_all(c), "tracks scored")
        return 0
    if cmd == "validate":
        from . import dna
        with db.session() as c:
            v = dna.validation(c)
        print(json.dumps({k: (v[k] if k == "tracks_analysed" else {kk: vv for kk, vv in v[k].items() if kk != "disagreements"}) for k in v}, indent=2))
        return 0
    if cmd == "bench":
        from . import bench
        print(json.dumps(bench.run(), indent=2))
        return 0
    if cmd == "stats":
        with db.session() as c:
            print(json.dumps(library.stats(c), indent=2))
        return 0
    if cmd == "duplicates":
        with db.session() as c:
            d = library.duplicates(c)
        for g in d["groups"]:
            print(f"[{g['kind']}]")
            for t in g["tracks"]:
                print("   ", t["path"])
        print(d["count"], "groups")
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
