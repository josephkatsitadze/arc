"""CLI:  python -m djint serve | add <folder> | scan | stats | duplicates"""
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
