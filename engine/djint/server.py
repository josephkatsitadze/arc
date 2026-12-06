"""Local HTTP API (127.0.0.1 only). The Tauri UI is its only client."""
from __future__ import annotations

import logging
import subprocess
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from typing import Any

from pydantic import BaseModel

from . import architect, config, cues, db, dna, explorer, export, library, logs, preview, rekordbox, sets, tidy, transitions, updates, userdata
from .jobs import jobs

log = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI):
    logs.setup()
    config.ensure_dirs()
    db.recover_if_damaged()
    applied = db.migrate()
    db.repoint_moved_paths()
    db.daily_backup()
    if applied:
        log.info("migrations applied: %s", applied)
    log.info("engine %s ready, db=%s", config.ENGINE_VERSION, config.DB_PATH)
    yield
    jobs.cancel_scan()
    jobs.cancel_analysis()


app = FastAPI(title="ARC engine", version=config.ENGINE_VERSION, lifespan=lifespan)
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


class AnalysisIn(BaseModel):
    track_ids: list[int] | None = None
    force: bool = False


class OverrideIn(BaseModel):
    field: str
    value: str | None


@app.get("/health")
def health():
    return {"ok": True, "version": config.ENGINE_VERSION, "db": str(config.DB_PATH), "recovery": db.LAST_RECOVERY}


# ---- update notice (the one network request; see updates.py) ------------
class UpdateSettingsIn(BaseModel):
    enabled: bool


class UpdateDismissIn(BaseModel):
    version: str


@app.get("/update")
def update_status(check: bool = True):
    """The update notice. check=True asks GitHub only when enabled and a day has passed."""
    return updates.check() if check else updates.status()


@app.post("/update/check")
def update_check_now():
    return updates.check(force=True)


@app.put("/update/settings")
def update_settings(body: UpdateSettingsIn):
    return updates.set_enabled(body.enabled)


@app.post("/update/dismiss")
def update_dismiss(body: UpdateDismissIn):
    return updates.dismiss(body.version)


@app.post("/update/open")
def update_open():
    return updates.open_release()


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


# ---- analysis ------------------------------------------------------------
@app.post("/analysis")
def analysis_start(body: AnalysisIn | None = None):
    b = body or AnalysisIn()
    if not jobs.start_analysis(b.track_ids, b.force):
        raise HTTPException(409, "analysis is already running")
    return jobs.analysis_status()


@app.post("/analysis/cancel")
def analysis_cancel():
    jobs.cancel_analysis()
    return jobs.analysis_status()


@app.get("/analysis/status")
def analysis_status():
    return jobs.analysis_status()


@app.post("/analysis/rescore")
def analysis_rescore():
    with db.session() as c:
        return {"tracks": dna.rescore_all(c)}


@app.get("/analysis/validation")
def analysis_validation():
    with db.session() as c:
        return dna.validation(c)


@app.get("/analysis/errors")
def analysis_errors():
    with db.session() as c:
        return [dict(r) for r in c.execute(
            "SELECT s.track_id, t.path, s.error FROM analysis_status s JOIN tracks t ON t.id=s.track_id WHERE s.status='error'")]


@app.get("/tracks/{track_id}/dna")
def track_dna(track_id: int):
    with db.session() as c:
        d = dna.track_detail(c, track_id)
    if d is None:
        raise HTTPException(404, "track not analysed yet")
    return d


class HotCueIn(BaseModel):
    start: float
    name: str | None = None
    color: str | None = None
    snap: str = "beat"


@app.get("/tracks/{track_id}/cues")
def hot_cues_get(track_id: int):
    with db.session() as c:
        return _bad(lambda: cues.state(c, track_id))


@app.put("/tracks/{track_id}/cues/{num}")
def hot_cue_put(track_id: int, num: int, body: HotCueIn):
    with db.session() as c:
        return _bad(lambda: cues.set_cue(c, track_id, num, body.start, name=body.name, color=body.color, snap_mode=body.snap))


@app.delete("/tracks/{track_id}/cues/{num}")
def hot_cue_delete(track_id: int, num: int):
    with db.session() as c:
        return _bad(lambda: cues.delete_cue(c, track_id, num))


@app.post("/tracks/{track_id}/cues/from-rekordbox")
def hot_cues_from_rb(track_id: int, replace: bool = False):
    with db.session() as c:
        return _bad(lambda: cues.from_rekordbox(c, track_id, replace))


class AutoCuesIn(BaseModel):
    track_ids: list[int] | None = None     # None: every analysed track
    mode: str = "fill"                     # fill: empty pads only | redo: also replace earlier automatic cues
    only_without_cues: bool = True         # skip tracks that already have cues of your own


@app.get("/tracks/{track_id}/cues/auto")
def hot_cues_auto_plan(track_id: int):
    with db.session() as c:
        return _bad(lambda: cues.auto_plan(c, track_id))


@app.post("/tracks/{track_id}/cues/auto")
def hot_cues_auto(track_id: int, mode: str = "fill"):
    with db.session() as c:
        return _bad(lambda: cues.auto_place(c, track_id, mode))


@app.post("/cues/auto")
def hot_cues_auto_bulk(body: AutoCuesIn):
    db.backup("before automatic hot cues")
    with db.session() as c:
        return _bad(lambda: cues.auto_bulk(c, body.track_ids, body.mode, body.only_without_cues))


@app.put("/tracks/{track_id}/analysis-override")
def analysis_override(track_id: int, body: OverrideIn):
    try:
        with db.session() as c:
            dna.set_override(c, track_id, body.field, body.value)
            return dna.track_detail(c, track_id)
    except ValueError as ex:
        raise HTTPException(400, str(ex))


# ---- library intelligence (Phase 4) ---------------------------------------
class QueryIn(BaseModel):
    query: dict[str, Any] = {}


class TagIn(BaseModel):
    name: str | None = None
    color: str | None = None


class TrackIdsIn(BaseModel):
    track_ids: list[int]
    remove: bool = False


class CrateIn(BaseModel):
    name: str | None = None
    kind: str = "manual"
    query: dict[str, Any] | None = None


class RatingIn(BaseModel):
    rating: int | None = None


def _bad(fn):
    try:
        return fn()
    except ValueError as ex:
        raise HTTPException(400, str(ex))


@app.post("/explorer/query")
def explorer_query(body: QueryIn):
    with db.session() as c:
        return _bad(lambda: explorer.query(c, body.query))


@app.get("/explorer/facets")
def explorer_facets():
    with db.session() as c:
        return explorer.facets(c)


@app.get("/explorer/overlooked")
def explorer_overlooked(limit: int = 60):
    with db.session() as c:
        return explorer.overlooked(c, limit)


@app.get("/explorer/near-duplicates")
def explorer_near_duplicates():
    with db.session() as c:
        return explorer.near_duplicates(c)


@app.get("/models")
def models_status():
    from .analysis import models
    return {"available": models.available(), "missing": models.missing(), "dir": str(models.MODEL_DIR),
            "source": models.BASE, "licence": "CC BY-NC-SA 4.0 (personal, non-commercial use)"}


@app.get("/tags")
def tags_list():
    with db.session() as c:
        return userdata.tags(c)


@app.post("/tags")
def tags_create(body: TagIn):
    with db.session() as c:
        return _bad(lambda: userdata.create_tag(c, body.name or "", body.color))


@app.patch("/tags/{tag_id}")
def tags_update(tag_id: int, body: TagIn):
    with db.session() as c:
        _bad(lambda: userdata.update_tag(c, tag_id, body.name, body.color))
        return userdata.tags(c)


@app.delete("/tags/{tag_id}")
def tags_delete(tag_id: int):
    with db.session() as c:
        userdata.delete_tag(c, tag_id)
        return {"ok": True}


@app.post("/tags/{tag_id}/tracks")
def tags_tracks(tag_id: int, body: TrackIdsIn):
    with db.session() as c:
        return {"changed": _bad(lambda: userdata.tag_tracks(c, tag_id, body.track_ids, body.remove))}


@app.get("/crates")
def crates_list():
    with db.session() as c:
        return userdata.crates(c)


@app.post("/crates")
def crates_create(body: CrateIn):
    with db.session() as c:
        return _bad(lambda: userdata.create_crate(c, body.name or "", body.kind, body.query))


@app.patch("/crates/{crate_id}")
def crates_update(crate_id: int, body: CrateIn):
    with db.session() as c:
        _bad(lambda: userdata.update_crate(c, crate_id, body.name, body.query))
        return userdata.crates(c)


@app.delete("/crates/{crate_id}")
def crates_delete(crate_id: int):
    with db.session() as c:
        userdata.delete_crate(c, crate_id)
        return {"ok": True}


@app.post("/crates/{crate_id}/tracks")
def crates_tracks(crate_id: int, body: TrackIdsIn):
    with db.session() as c:
        return {"changed": _bad(lambda: userdata.crate_tracks(c, crate_id, body.track_ids, body.remove))}


@app.put("/tracks/{track_id}/rating")
def track_rating(track_id: int, body: RatingIn):
    with db.session() as c:
        _bad(lambda: userdata.set_rating(c, track_id, body.rating))
        return userdata.track_user(c, track_id)


# ---- Set Architect (Phase 5) -------------------------------------------------
class SetIn(BaseModel):
    name: str | None = None
    preset: str | None = None
    brief: dict[str, Any] | None = None
    curves: dict[str, list[list[float]]] | None = None
    reset_curves: list[str] | None = None


class SlotsIn(BaseModel):
    track_ids: list[int | None]


def _set(c, set_id: int) -> dict:
    try:
        return sets.load(c, set_id)
    except KeyError:
        raise HTTPException(404, "set not found")


def _set_view(c, set_id: int) -> dict:
    s = _set(c, set_id)
    return {**architect.describe(c, s), "analysis": architect.analyse(c, s)}


@app.get("/set-options")
def set_options():
    return sets.options()


@app.get("/sets")
def sets_list():
    with db.session() as c:
        return sets.list_sets(c)


@app.post("/sets")
def sets_create(body: SetIn):
    with db.session() as c:
        sid = _bad(lambda: sets.create(c, body.name or "", body.preset, body.brief))
        return _set_view(c, sid)


@app.get("/sets/{set_id}")
def sets_get(set_id: int):
    with db.session() as c:
        return _set_view(c, set_id)


@app.patch("/sets/{set_id}")
def sets_update(set_id: int, body: SetIn):
    with db.session() as c:
        _set(c, set_id)
        _bad(lambda: sets.update(c, set_id, body.name, body.brief, body.curves, body.reset_curves))
        return _set_view(c, set_id)


@app.delete("/sets/{set_id}")
def sets_delete(set_id: int):
    with db.session() as c:
        _set(c, set_id)
        sets.delete(c, set_id)
        return {"ok": True}


@app.put("/sets/{set_id}/slots")
def sets_slots(set_id: int, body: SlotsIn):
    with db.session() as c:
        _set(c, set_id)
        _bad(lambda: sets.set_slots(c, set_id, body.track_ids))
        return _set_view(c, set_id)


@app.get("/sets/{set_id}/recommend")
def sets_recommend(set_id: int, slot: int, limit: int = 12):
    with db.session() as c:
        s = _set(c, set_id)
        return _bad(lambda: architect.recommend(c, s, slot, max(1, min(limit, 50))))


# ---- Transition Lab (Phase 6) ----------------------------------------------
class PlanIn(BaseModel):
    out_bar: int | None = None
    in_bar: int | None = None
    bars: int | None = None


class TransitionIn(BaseModel):
    a: int
    b: int
    plan: PlanIn | None = None
    reset_plan: bool = False
    accepted: list[str] | None = None
    rating: int | None = None
    clear_rating: bool = False
    note: str | None = None


class PreviewIn(BaseModel):
    a: int
    b: int
    plan: PlanIn | None = None
    approach: str = "blend"
    gain_b_db: float = 0.0
    swap: float | None = None
    master: str = "a"
    stretch: str = "keylock"
    pre_bars: int = 8
    post_bars: int = 8
    match_loudness: bool = True
    phase_correct: bool = True
    nudge_ms: float = 0.0


@app.get("/transitions/pair")
def transition_pair(a: int, b: int, out_bar: int | None = None, in_bar: int | None = None, bars: int | None = None):
    with db.session() as c:
        return _bad(lambda: transitions.evaluate(c, a, b, {"out_bar": out_bar, "in_bar": in_bar, "bars": bars}))


@app.put("/transitions/pair")
def transition_save(body: TransitionIn):
    with db.session() as c:
        def go():
            transitions.save(c, body.a, body.b, plan=body.plan.model_dump() if body.plan else None,
                             reset_plan=body.reset_plan, accepted=body.accepted, rating=body.rating,
                             clear_rating=body.clear_rating, note=body.note)
            return transitions.evaluate(c, body.a, body.b)
        return _bad(go)


@app.get("/transitions/next")
def transition_next(a: int, limit: int = 12, direction: str = "any", max_tempo_change: float = 6.0,
                    include_rated_low: bool = False, compatible_keys: bool = False):
    with db.session() as c:
        return _bad(lambda: transitions.next_tracks(c, a, limit=min(max(limit, 1), 50), direction=direction,
                                                    max_tempo_change=max_tempo_change, include_rated_low=include_rated_low,
                                                    compatible_keys=compatible_keys))


@app.post("/transitions/mix-cues")
def transition_mix_cues(a: int, b: int):
    with db.session() as c:
        return _bad(lambda: transitions.save_mix_cues(c, a, b))


@app.get("/sets/{set_id}/transitions")
def set_transitions(set_id: int):
    with db.session() as c:
        s = _set(c, set_id)
        return transitions.for_set(c, s)


@app.get("/transitions/preview-status")
def preview_status():
    why = preview.available()
    return {"available": why is None, "reason": why, "approaches": preview.APPROACHES}


@app.post("/transitions/preview")
def transition_preview(body: PreviewIn):
    with db.session() as c:
        def go():
            e = transitions.evaluate(c, body.a, body.b, body.plan.model_dump() if body.plan else None)
            r = preview.render(c, body.a, body.b, e["plan"], approach=body.approach, gain_b_db=body.gain_b_db,
                               swap=body.swap, master=body.master, stretch=body.stretch, pre_bars=body.pre_bars,
                               post_bars=body.post_bars, match_loudness=body.match_loudness,
                               phase_correct=body.phase_correct, nudge_ms=body.nudge_ms)
            transitions.save(c, body.a, body.b, settings={k: v for k, v in body.model_dump().items()
                                                          if k in ("approach", "gain_b_db", "swap", "master", "stretch",
                                                                   "pre_bars", "post_bars", "match_loudness",
                                                                   "phase_correct", "nudge_ms")})
            return r
        try:
            return _bad(go)
        except RuntimeError as ex:
            raise HTTPException(503, str(ex))


@app.get("/previews/{name}")
def preview_file(name: str):
    p = config.PREVIEW_DIR / name
    if not name.endswith(".wav") or "/" in name or ".." in name or not p.exists():
        raise HTTPException(404, "preview not found (it may have been cleared from the cache)")
    return FileResponse(p, media_type="audio/wav")


@app.post("/client-log")
def client_log(body: dict[str, Any]):
    """Diagnostics from the UI (e.g. media errors inside the macOS webview), written to the engine log."""
    log.warning("client: %s", str(body.get("message", ""))[:2000])
    return {"ok": True}


@app.post("/tracks/{track_id}/opened")
def track_opened(track_id: int):
    with db.session() as c:
        userdata.mark_opened(c, track_id)
        return {"ok": True}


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
    ext = Path(r["path"]).suffix.lower()
    return FileResponse(r["path"], media_type=_AUDIO_TYPES.get(ext))


# Standard media types (WebKit, used by the macOS app, does not recognise e.g. audio/x-flac).
_AUDIO_TYPES = {".flac": "audio/flac", ".wav": "audio/wav", ".aif": "audio/aiff", ".aiff": "audio/aiff",
                ".mp3": "audio/mpeg", ".m4a": "audio/mp4", ".aac": "audio/aac", ".ogg": "audio/ogg", ".opus": "audio/ogg"}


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


class RemoveIn(BaseModel):
    remove: list[int]


@app.get("/quality")
def quality_summary():
    with db.session() as c:
        return tidy.quality_summary(c)


@app.get("/tracks/{track_id}/quality")
def track_quality(track_id: int):
    with db.session() as c:
        return {"quality": tidy.track_quality(c, track_id)}


@app.get("/duplicates/review")
def duplicates_review():
    with db.session() as c:
        return tidy.review(c)


@app.post("/duplicates/plan")
def duplicates_plan(body: RemoveIn):
    with db.session() as c:
        return _bad(lambda: tidy.plan(c, body.remove))


@app.post("/duplicates/trash")
def duplicates_trash(body: RemoveIn):
    if jobs.busy:
        raise HTTPException(409, "a scan is running: wait for it to finish")
    with db.session() as c:
        return _bad(lambda: tidy.trash(c, body.remove))


class IdsIn(BaseModel):
    ids: list[int]


@app.post("/duplicates/restore")
def duplicates_restore(body: IdsIn):
    with db.session() as c:
        return tidy.restore(c, body.ids)


@app.get("/duplicates/trash-log")
def duplicates_trash_log():
    with db.session() as c:
        return tidy.trash_history(c)


@app.get("/duplicates")
def duplicates():
    with db.session() as c:
        return library.duplicates(c)


@app.post("/backup")
def make_backup():
    p = db.backup("manual")
    return {"path": str(p) if p else None}


# ---- backups & recovery (Phase 8) ----------------------------------------
class RestoreIn(BaseModel):
    name: str


@app.get("/backups")
def backups_list():
    return {"backups": db.backups(), "dir": str(config.BACKUP_DIR), "keep": config.MAX_BACKUPS,
            "check": db.check(), "recovery": db.LAST_RECOVERY}


@app.post("/backups/restore")
def backups_restore(body: RestoreIn):
    if jobs.busy or jobs.analysing:
        raise HTTPException(409, "wait for the scan/analysis to finish before restoring")
    return _bad(lambda: db.restore(body.name))


# ---- Rekordbox (read-only) -----------------------------------------------
class RbImportIn(BaseModel):
    source: str = "master.db"      # master.db | xml
    path: str | None = None


class RbCrateIn(BaseModel):
    name: str | None = None


@app.get("/rekordbox")
def rb_summary():
    with db.session() as c:
        return rekordbox.summary(c)


@app.post("/rekordbox/import")
def rb_import(body: RbImportIn):
    if body.source not in ("master.db", "xml"):
        raise HTTPException(400, "source must be master.db or xml")
    if body.source == "xml" and not body.path:
        raise HTTPException(400, "choose the rekordbox.xml file")
    db.backup("pre-rekordbox-import")
    with db.session() as c:
        try:
            return _bad(lambda: rekordbox.import_from(c, body.source, body.path))
        except RuntimeError as ex:
            raise HTTPException(503, str(ex))


@app.get("/rekordbox/playlists")
def rb_playlists():
    with db.session() as c:
        return {"playlists": rekordbox.playlists(c)}


@app.get("/rekordbox/playlists/{pid}")
def rb_playlist(pid: str):
    with db.session() as c:
        return {"tracks": rekordbox.playlist_tracks(c, pid)}


@app.post("/rekordbox/playlists/{pid}/crate")
def rb_to_crate(pid: str, body: RbCrateIn):
    with db.session() as c:
        return _bad(lambda: rekordbox.to_crate(c, pid, body.name))


@app.get("/rekordbox/track/{track_id}")
def rb_track(track_id: int):
    with db.session() as c:
        return {"rekordbox": rekordbox.track_info(c, track_id)}


@app.post("/rekordbox/pick-xml")
def rb_pick_xml():
    script = 'POSIX path of (choose file with prompt "Choose the rekordbox.xml exported from Rekordbox" of type {"xml", "public.xml"})'
    r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True)
    return {"path": r.stdout.strip() if r.returncode == 0 else None}


# ---- export ----------------------------------------------------------------
class M3uIn(BaseModel):
    source: str
    path: str | None = None


class XmlIn(BaseModel):
    sources: list[str]
    path: str | None = None
    name: str | None = None
    bpm_key: bool = True
    cues: bool = True
    grid: bool = False
    hot_cues: bool = True
    auto_cues: bool = False        # fill tracks without cues of your own with automatic cues first


class SaveIn(BaseModel):
    name: str
    ext: str


class PathIn(BaseModel):
    path: str


class UsbIn(BaseModel):
    source: str
    volume: str


@app.get("/export/sources")
def export_sources():
    with db.session() as c:
        return {"sources": export.sources(c), "dir": str(export.EXPORT_DIR)}


@app.get("/export/history")
def export_history():
    with db.session() as c:
        return {"exports": export.history(c)}


@app.post("/export/m3u8")
def export_m3u8(body: M3uIn):
    with db.session() as c:
        return _bad(lambda: export.export_m3u8(c, body.source, body.path))


@app.post("/export/xml")
def export_xml(body: XmlIn):
    with db.session() as c:
        return _bad(lambda: export.export_xml(c, body.sources, body.path, bpm_key=body.bpm_key, cues=body.cues,
                                              grid=body.grid, name=body.name, hot_cues=body.hot_cues,
                                              auto_cues=body.auto_cues))


@app.post("/export/pick-save")
def export_pick_save(body: SaveIn):
    """Native save dialog (macOS)."""
    if body.ext not in (".xml", ".m3u8"):
        raise HTTPException(400, "bad extension")
    export.EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    default = export._safe_name(body.name) + body.ext
    script = (f'POSIX path of (choose file name with prompt "Save export as" default name "{default.replace(chr(34), "")}" '
              f'default location (POSIX file "{export.EXPORT_DIR}"))')
    r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True)
    if r.returncode != 0:
        return {"path": None}
    p = r.stdout.strip()
    return {"path": p if p.lower().endswith(body.ext) else p + body.ext}


@app.post("/export/reveal")
def export_reveal(body: PathIn):
    p = Path(body.path)
    with db.session() as c:
        known = c.execute("SELECT 1 FROM exports WHERE path=? OR backup_path=?", (str(p), str(p))).fetchone()
    if not known or not p.exists():
        raise HTTPException(404, "file not found")
    subprocess.run(["open", "-R", str(p)], check=False)
    return {"ok": True}


@app.get("/usb/volumes")
def usb_volumes():
    return {"volumes": export.volumes(), "profile": export.DEVICE_PROFILE}


@app.get("/usb/check")
def usb_check(source: str, volume: str | None = None):
    with db.session() as c:
        return _bad(lambda: export.usb_check(c, source, volume))


@app.post("/usb/copy")
def usb_copy(body: UsbIn):
    with db.session() as c:
        return _bad(lambda: export.usb_copy(c, body.source, body.volume))


@app.get("/usb/status")
def usb_status():
    return export.usb_status()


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
