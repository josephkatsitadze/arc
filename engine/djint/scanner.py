"""Library scanner: recursive walk, incremental change detection, move detection,
metadata + artwork extraction. Music files are only ever read."""
from __future__ import annotations

import hashlib
import io
import logging
import os
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path

from PIL import Image

from . import config, db, metadata

log = logging.getLogger(__name__)

ART_MAX = 600
BATCH = 50
TRACK_FIELDS = [
    "format", "codec", "sample_rate", "bit_depth", "bitrate", "channels", "duration", "audio_md5",
    "title", "artist", "album", "album_artist", "genre", "year", "label", "comment",
    "track_number", "isrc", "tag_bpm", "tag_key",
]


@dataclass
class ScanProgress:
    scan_id: int | None = None
    state: str = "idle"  # idle | walking | reading | finishing | done | cancelled | error
    phase_detail: str = ""
    folders: list[str] = field(default_factory=list)
    offline_folders: list[str] = field(default_factory=list)
    total: int = 0
    processed: int = 0
    new: int = 0
    updated: int = 0
    unchanged: int = 0
    moved: int = 0
    missing: int = 0
    errors: int = 0
    current: str = ""
    started_at: float | None = None
    finished_at: float | None = None
    message: str = ""

    def to_dict(self) -> dict:
        d = asdict(self)
        if self.started_at:
            end = self.finished_at or time.time()
            d["elapsed_s"] = round(end - self.started_at, 1)
        return d


def _walk(root: Path, cancel: threading.Event) -> list[Path]:
    out: list[Path] = []
    stack = [root]
    while stack and not cancel.is_set():
        d = stack.pop()
        try:
            with os.scandir(d) as it:
                for e in it:
                    if e.name.startswith("."):
                        continue  # hidden files and macOS AppleDouble "._" files
                    try:
                        if e.is_dir(follow_symlinks=False):
                            stack.append(Path(e.path))
                        elif e.is_file() and Path(e.name).suffix.lower() in config.AUDIO_EXTENSIONS:
                            out.append(Path(e.path))
                    except OSError:
                        continue
        except OSError as ex:
            log.warning("cannot list %s: %s", d, ex)
    return out


class ArtworkStore:
    """Deduplicated artwork cache. Images are downscaled copies; originals stay in the file."""

    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn
        self.cache: dict[str, int] = {r["sha1"]: r["id"] for r in conn.execute("SELECT id, sha1 FROM artwork")}
        self.folder_cache: dict[Path, int | None] = {}

    def put(self, data: bytes) -> int | None:
        sha1 = hashlib.sha1(data).hexdigest()
        if sha1 in self.cache:
            return self.cache[sha1]
        try:
            img = Image.open(io.BytesIO(data))
            img.load()
            w, h = img.size
            if img.mode not in ("RGB", "L"):
                img = img.convert("RGB")
            img.thumbnail((ART_MAX, ART_MAX))
            name = f"{sha1}.jpg"
            img.save(config.ARTWORK_DIR / name, "JPEG", quality=88)
        except Exception as ex:  # corrupt embedded image: not fatal for the track
            log.info("artwork decode failed: %s", ex)
            return None
        cur = self.conn.execute(
            "INSERT OR IGNORE INTO artwork(sha1, mime, width, height, file_name) VALUES (?,?,?,?,?)",
            (sha1, "image/jpeg", w, h, name),
        )
        art_id = cur.lastrowid or self.conn.execute("SELECT id FROM artwork WHERE sha1=?", (sha1,)).fetchone()[0]
        self.cache[sha1] = art_id
        return art_id

    def folder_art(self, folder: Path) -> int | None:
        if folder in self.folder_cache:
            return self.folder_cache[folder]
        art_id = None
        for n in config.FOLDER_ART_NAMES:
            p = folder / n
            if p.is_file():
                try:
                    art_id = self.put(p.read_bytes())
                except OSError:
                    pass
                if art_id:
                    break
        self.folder_cache[folder] = art_id
        return art_id


def _read_one(path: Path) -> tuple[Path, os.stat_result | None, metadata.FileMeta | None, str | None, str | None]:
    try:
        st = path.stat()
        qh = metadata.quick_hash(path, st.st_size)
        try:
            meta = metadata.read(path)
        except Exception as ex:
            log.info("mutagen could not read %s (%s); using ffprobe", path.name, type(ex).__name__)
            meta = metadata.read_ffprobe(path)
            meta.codec = f"{meta.codec} (ffprobe)"
        if not meta.title and not meta.artist:
            # e.g. AIFF with native NAME/AUTH chunks instead of ID3: mutagen sees no tags
            try:
                ff = metadata.read_ffprobe(path)
                for k in ("title", "artist", "album", "album_artist", "genre", "year", "label", "comment",
                          "track_number", "isrc", "tag_bpm", "tag_key"):
                    if getattr(meta, k) is None:
                        setattr(meta, k, getattr(ff, k))
                if meta.picture is None:
                    meta.picture, meta.picture_mime = ff.picture, ff.picture_mime
            except Exception:
                pass
        return path, st, meta, qh, None
    except Exception as ex:
        try:
            st = path.stat()
        except OSError:
            st = None
        return path, st, None, None, f"{type(ex).__name__}: {ex}"


class Scanner:
    def __init__(self, folder_ids: list[int] | None = None, workers: int = 8):
        self.folder_ids = folder_ids
        self.workers = workers
        self.progress = ScanProgress(state="starting")
        self.cancel = threading.Event()

    def run(self) -> ScanProgress:
        p = self.progress
        p.started_at = time.time()
        conn = db.connect()
        try:
            self._run(conn)
        except Exception as ex:
            log.exception("scan failed")
            p.state, p.message = "error", f"{type(ex).__name__}: {ex}"
        finally:
            p.finished_at = time.time()
            if p.scan_id:
                conn.execute(
                    "UPDATE scan_runs SET finished_at=datetime('now'), status=?, files_seen=?, files_new=?, files_updated=?,"
                    " files_unchanged=?, files_missing=?, files_moved=?, errors=? WHERE id=?",
                    (p.state, p.total, p.new, p.updated, p.unchanged, p.missing, p.moved, p.errors, p.scan_id),
                )
                conn.commit()
            conn.close()
        return p

    def _run(self, conn: sqlite3.Connection) -> None:
        p = self.progress
        q = "SELECT id, path FROM library_folders WHERE enabled=1"
        args: tuple = ()
        if self.folder_ids:
            q += f" AND id IN ({','.join('?' * len(self.folder_ids))})"
            args = tuple(self.folder_ids)
        folders = [(r["id"], Path(r["path"])) for r in conn.execute(q, args)]
        p.folders = [str(f) for _, f in folders]
        p.scan_id = conn.execute("INSERT INTO scan_runs(folders) VALUES (?)", ("\n".join(p.folders),)).lastrowid
        conn.commit()

        # 1. walk
        p.state = "walking"
        files: list[tuple[int, Path, Path]] = []  # (folder_id, root, file)
        online: list[tuple[int, Path]] = []
        for fid, root in folders:
            if not root.is_dir():
                p.offline_folders.append(str(root))  # e.g. unplugged drive: never mark its tracks missing
                continue
            online.append((fid, root))
            p.phase_detail = str(root)
            files += [(fid, root, f) for f in _walk(root, self.cancel)]
        if self.cancel.is_set():
            p.state = "cancelled"
            return
        p.total = len(files)
        seen = {str(f) for _, _, f in files}

        # 2. existing rows for these folders
        existing: dict[str, sqlite3.Row] = {}
        gone_by_hash: dict[str, int] = {}
        for fid, root in online:
            for r in conn.execute(
                "SELECT id, path, file_size, file_mtime, quick_hash, missing, scan_error FROM tracks WHERE folder_id=? OR path LIKE ?",
                (fid, str(root).rstrip("/") + "/%"),
            ):
                existing[r["path"]] = r
                if r["path"] not in seen and r["quick_hash"]:
                    gone_by_hash.setdefault(r["quick_hash"], r["id"])

        # 3. classify
        todo: list[tuple[int, Path, Path]] = []
        unchanged_ids: list[int] = []
        for fid, root, f in files:
            row = existing.get(str(f))
            if row is not None and not row["missing"] and not row["scan_error"]:  # errored files are retried
                try:
                    st = f.stat()
                except OSError:
                    todo.append((fid, root, f))
                    continue
                if row["file_size"] == st.st_size and abs((row["file_mtime"] or 0) - st.st_mtime) < 1e-3:
                    unchanged_ids.append(row["id"])
                    continue
            todo.append((fid, root, f))
        p.unchanged = len(unchanged_ids)
        p.processed = p.unchanged
        for i in range(0, len(unchanged_ids), 500):
            chunk = unchanged_ids[i : i + 500]
            conn.execute(
                f"UPDATE tracks SET last_seen_at=datetime('now') WHERE id IN ({','.join('?' * len(chunk))})", chunk
            )
        conn.commit()

        # 4. read metadata in parallel, write on this thread
        p.state = "reading"
        art = ArtworkStore(conn)
        folder_of = {str(f): (fid, root) for fid, root, f in todo}
        pending = 0
        with ThreadPoolExecutor(max_workers=self.workers) as pool:
            for path, st, meta, qh, err in pool.map(_read_one, [f for _, _, f in todo]):
                if self.cancel.is_set():
                    break
                fid, root = folder_of[str(path)]
                p.current = path.name
                self._store(conn, art, fid, root, path, st, meta, qh, err, existing, gone_by_hash)
                p.processed += 1
                pending += 1
                if pending >= BATCH:
                    conn.commit()
                    pending = 0
        conn.commit()
        if self.cancel.is_set():
            p.state = "cancelled"
            return

        # 5. missing files (only within folders that are online)
        p.state = "finishing"
        for path, row in existing.items():
            if path not in seen and not row["missing"] and not os.path.exists(path):
                moved = conn.execute("SELECT 1 FROM tracks WHERE id=? AND path!=?", (row["id"], path)).fetchone()
                if moved is None:
                    conn.execute("UPDATE tracks SET missing=1 WHERE id=?", (row["id"],))
                    p.missing += 1
        for fid, _ in online:
            conn.execute("UPDATE library_folders SET last_scanned_at=datetime('now') WHERE id=?", (fid,))
        conn.commit()
        p.current = ""
        p.state = "done"

    def _store(self, conn, art: ArtworkStore, fid, root: Path, path: Path, st, meta, qh, err, existing, gone_by_hash):
        p = self.progress
        spath = str(path)
        rel = os.path.relpath(spath, root)
        size = st.st_size if st else None
        mtime = st.st_mtime if st else None
        if err or meta is None:
            p.errors += 1
            conn.execute("INSERT INTO scan_errors(scan_id, path, error) VALUES (?,?,?)", (p.scan_id, spath, err))
            conn.execute(
                "INSERT INTO tracks(folder_id, path, rel_path, file_size, file_mtime, format, scan_error, last_seen_at)"
                " VALUES (?,?,?,?,?,?,?,datetime('now'))"
                " ON CONFLICT(path) DO UPDATE SET scan_error=excluded.scan_error, file_size=excluded.file_size,"
                " file_mtime=excluded.file_mtime, last_seen_at=excluded.last_seen_at, missing=0",
                (fid, spath, rel, size, mtime, path.suffix.lower().lstrip("."), err),
            )
            return

        art_id = art.put(meta.picture) if meta.picture else None
        if art_id is None:
            art_id = art.folder_art(path.parent)
        values = {k: getattr(meta, k) for k in TRACK_FIELDS}
        values.update(
            folder_id=fid, path=spath, rel_path=rel, file_size=size, file_mtime=mtime, quick_hash=qh,
            artwork_id=art_id, scan_error=None, missing=0,
        )

        row = existing.get(spath)
        moved_id = None
        if row is None and qh in gone_by_hash:
            moved_id = gone_by_hash.pop(qh)
        if row is not None or moved_id is not None:
            tid = row["id"] if row is not None else moved_id
            sets = ", ".join(f"{k}=?" for k in values)
            conn.execute(
                f"UPDATE tracks SET {sets}, date_modified=datetime('now'), last_seen_at=datetime('now') WHERE id=?",
                (*values.values(), tid),
            )
            if moved_id is not None:
                p.moved += 1
                log.info("moved: track %s -> %s", tid, spath)
            else:
                p.updated += 1
        else:
            cols = ", ".join(values)
            conn.execute(
                f"INSERT INTO tracks({cols}, last_seen_at) VALUES ({','.join('?' * len(values))}, datetime('now'))",
                tuple(values.values()),
            )
            p.new += 1
