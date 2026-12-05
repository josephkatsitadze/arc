"""Local HTTP API (127.0.0.1 only). The Tauri UI is its only client."""
from __future__ import annotations

import logging
import subprocess
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel

from . import config, db, library, logs
from .jobs import jobs

log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI):
    logs.setup()
    config.ensure_dirs()
    applied = db.migrate()
    if applied:
        log.info("migrations applied: %s", applied)
    log.info("engine %s ready, db=%s", config.ENGINE_VERSION, config.DB_PATH)
    yield
    jobs.cancel_scan()


app = FastAPI(title="DJ Intelligence engine", version=config.ENGINE_VERSION, lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["tauri://localhost", "http://tauri.localhost", "http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)


class FolderIn(BaseModel):
    path: str


class ScanIn(BaseModel):
    folder_ids: list[int] | None = None


class OverrideIn(BaseModel):
    field: str
    value: str | None


@app.get("/health")
def health():
    return {"ok": True, "version": config.ENGINE_VERSION, "db": str(config.DB_PATH)}


# ---- folders -------------------------------------------------------------
@app.get("/folders")
def folders():
    with db.session() as c:
        rows = c.execute(
            "SELECT f.*, (SELECT COUNT(*) FROM tracks t WHERE t.folder_id=f.id AND t.missing=0) AS track_count"
            " FROM library_folders f ORDER BY f.path"
        ).fetchall()
        return [dict(r) | {"online": Path(r["path"]).is_dir()} for r in rows]


@app.post("/folders")
def add_folder(body: FolderIn):
    p = Path(body.path).expanduser().resolve()
    if not p.is_dir():
        raise HTTPException(400, f"not a folder: {p}")
    with db.session() as c:
        for r in c.execute("SELECT path FROM library_folders"):
            other = Path(r["path"])
            if p == other:
                raise HTTPException(409, "folder already in library")
            if other in p.parents:
                raise HTTPException(409, f"already covered by {other}")
            if p in other.parents:
                raise HTTPException(409, f"contains existing folder {other}; remove that first")
        fid = c.execute("INSERT INTO library_folders(path) VALUES (?)", (str(p),)).lastrowid
    return {"id": fid, "path": str(p)}


@app.delete("/folders/{folder_id}")
def remove_folder(folder_id: int):
    """Forgets the folder and its track rows. Never touches files on disk."""
    db.backup("pre-remove-folder")
    with db.session() as c:
        c.execute("DELETE FROM tracks WHERE folder_id=?", (folder_id,))
        c.execute("DELETE FROM library_folders WHERE id=?", (folder_id,))
    return {"ok": True}


@app.post("/folders/pick")
def pick_folder():
    """Native macOS folder chooser, for when the UI runs outside Tauri (browser dev mode)."""
    script = 'POSIX path of (choose folder with prompt "Choose a music folder")'
    r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True)
    if r.returncode != 0:
        return {"path": None}
    return {"path": r.stdout.strip()}


# ---- scanning ------------------------------------------------------------
@app.post("/scan")
def scan(body: ScanIn | None = None):
    if not jobs.start_scan(body.folder_ids if body else None):
        raise HTTPException(409, "a scan is already running")
    return jobs.status()


@app.post("/scan/cancel")
def scan_cancel():
    jobs.cancel_scan()
    return jobs.status()


@app.get("/scan/status")
def scan_status():
    return jobs.status()


@app.get("/scan/history")
def scan_history(limit: int = 10):
    with db.session() as c:
        return [dict(r) for r in c.execute("SELECT * FROM scan_runs ORDER BY id DESC LIMIT ?", (limit,))]


@app.get("/scan/errors")
def scan_errors():
    with db.session() as c:
        return [dict(r) for r in c.execute(
            "SELECT id, path, scan_error FROM tracks WHERE scan_error IS NOT NULL ORDER BY path")]


# ---- tracks --------------------------------------------------------------
@app.get("/tracks")
def tracks(q: str = "", sort: str = "artist", desc: bool = False, format: str | None = None,
           folder_id: int | None = None, limit: int = 100000, offset: int = 0):
    with db.session() as c:
        return library.list_tracks(c, q, sort, desc, format, folder_id, True, limit, offset)


@app.get("/tracks/{track_id}")
def track(track_id: int):
    with db.session() as c:
        t = library.get_track(c, track_id)
    if not t:
        raise HTTPException(404, "track not found")
    return t


@app.put("/tracks/{track_id}/override")
def override(track_id: int, body: OverrideIn):
    try:
        with db.session() as c:
            library.set_override(c, track_id, body.field, body.value)
            return library.get_track(c, track_id)
    except ValueError as ex:
        raise HTTPException(400, str(ex))


@app.post("/tracks/{track_id}/reveal")
def reveal(track_id: int):
    with db.session() as c:
        r = c.execute("SELECT path FROM tracks WHERE id=?", (track_id,)).fetchone()
    if not r or not Path(r["path"]).exists():
        raise HTTPException(404, "file not found")
    subprocess.run(["open", "-R", r["path"]], check=False)
    return {"ok": True}


@app.get("/tracks/{track_id}/audio")
def audio(track_id: int):
    """Streams the original file (read-only) for in-app listening."""
    with db.session() as c:
        r = c.execute("SELECT path FROM tracks WHERE id=?", (track_id,)).fetchone()
    if not r or not Path(r["path"]).exists():
        raise HTTPException(404, "file not found")
    return FileResponse(r["path"])


@app.get("/artwork/{art_id}")
def artwork(art_id: int):
    with db.session() as c:
        r = c.execute("SELECT file_name FROM artwork WHERE id=?", (art_id,)).fetchone()
    if not r:
        raise HTTPException(404)
    return FileResponse(config.ARTWORK_DIR / r["file_name"], media_type="image/jpeg",
                        headers={"Cache-Control": "max-age=31536000, immutable"})


# ---- library health --------------------------------------------------------
@app.get("/stats")
def stats():
    with db.session() as c:
        return library.stats(c)


@app.get("/duplicates")
def duplicates():
    with db.session() as c:
        return library.duplicates(c)


@app.post("/backup")
def make_backup():
    p = db.backup("manual")
    return {"path": str(p) if p else None}


def _watch_parent() -> None:
    """When started by the desktop app, exit if the app goes away (crash, force-quit, kill),
    so no orphaned engine is left holding the port."""
    import os
    import threading
    import time

    parent = os.environ.get("DJINT_PARENT_PID")
    if not parent:
        return

    def loop() -> None:
        while True:
            time.sleep(1.5)
            if os.getppid() != int(parent):
                log.info("desktop app exited; stopping engine")
                os._exit(0)

    threading.Thread(target=loop, name="parent-watch", daemon=True).start()


def main() -> None:
    import uvicorn
    _watch_parent()
    uvicorn.run(app, host=config.HOST, port=config.PORT, log_level="warning")


if __name__ == "__main__":
    main()
