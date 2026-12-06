"""SQLite access: connections, numbered migrations, backups."""
from __future__ import annotations

import logging
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Iterator

from . import config

log = logging.getLogger(__name__)
MIGRATIONS_DIR = Path(__file__).parent / "migrations"


def connect(path: Path | None = None) -> sqlite3.Connection:
    conn = sqlite3.connect(path or config.DB_PATH, timeout=30, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = NORMAL")
    return conn


@contextmanager
def session(path: Path | None = None) -> Iterator[sqlite3.Connection]:
    conn = connect(path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def backup(reason: str = "manual", path: Path | None = None) -> Path | None:
    """Consistent online backup using SQLite's backup API. Keeps the newest MAX_BACKUPS."""
    src_path = path or config.DB_PATH
    if not src_path.exists():
        return None
    config.BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    dest = config.BACKUP_DIR / f"library-{stamp}-{reason}.db"
    src = sqlite3.connect(src_path)
    dst = sqlite3.connect(dest)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    backups = sorted(config.BACKUP_DIR.glob("library-*.db"))
    for old in backups[: max(0, len(backups) - config.MAX_BACKUPS)]:
        old.unlink(missing_ok=True)
    log.info("database backup written: %s", dest)
    return dest


def _applied(conn: sqlite3.Connection) -> set[str]:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations (name TEXT PRIMARY KEY, applied_at TEXT NOT NULL DEFAULT (datetime('now')))"
    )
    return {r[0] for r in conn.execute("SELECT name FROM schema_migrations")}


def migrate(path: Path | None = None) -> list[str]:
    """Apply pending migrations in order. Backs the DB up first if anything is pending."""
    db_path = path or config.DB_PATH
    db_path.parent.mkdir(parents=True, exist_ok=True)
    existed = db_path.exists()
    conn = connect(db_path)
    try:
        done = _applied(conn)
        pending = [p for p in sorted(MIGRATIONS_DIR.glob("*.sql")) if p.stem not in done]
        if not pending:
            return []
        if existed and done:
            conn.close()
            backup("pre-migration", db_path)
            conn = connect(db_path)
        for p in pending:
            log.info("applying migration %s", p.stem)
            conn.executescript("BEGIN;\n" + p.read_text() + f"\nINSERT INTO schema_migrations(name) VALUES ('{p.stem}');\nCOMMIT;")
        return [p.stem for p in pending]
    finally:
        conn.close()


# ------------------------------------------------------------------ health & recovery ---
def check(path: Path | None = None) -> str:
    """'ok', or SQLite's description of what is wrong (or why the file can't be opened)."""
    p = path or config.DB_PATH
    try:
        conn = sqlite3.connect(f"file:{p}?mode=ro", uri=True, timeout=10)
        try:
            rows = [r[0] for r in conn.execute("PRAGMA quick_check(5)")]
        finally:
            conn.close()
    except sqlite3.DatabaseError as ex:
        return str(ex)
    return "ok" if rows == ["ok"] else "; ".join(rows)


def backups() -> list[dict]:
    out = []
    for p in sorted(config.BACKUP_DIR.glob("library-*.db"), reverse=True):
        m = p.stem.split("-", 3)  # library-YYYYMMDD-HHMMSS-reason
        when = None
        if len(m) >= 3:
            try:
                when = datetime.strptime(m[1] + m[2], "%Y%m%d%H%M%S").isoformat(sep=" ")
            except ValueError:
                pass
        out.append({"name": p.name, "size": p.stat().st_size, "created": when, "reason": m[3] if len(m) > 3 else ""})
    return out


def _backup_path(name: str) -> Path:
    p = config.BACKUP_DIR / name
    if "/" in name or ".." in name or not name.startswith("library-") or not p.exists():
        raise ValueError("backup not found")
    return p


def restore(name: str, path: Path | None = None) -> dict:
    """Copy a backup over the live database (after backing the live one up). Works with the
    engine running: SQLite's backup API copies page by page under a lock."""
    src_path = _backup_path(name)
    state = check(src_path)
    if state != "ok":
        raise ValueError(f"that backup is damaged ({state}); choose another")
    dst_path = path or config.DB_PATH
    safety = backup("pre-restore", dst_path) if check(dst_path) == "ok" else None
    src = sqlite3.connect(f"file:{src_path}?mode=ro", uri=True)
    dst = sqlite3.connect(dst_path, timeout=30)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    applied = migrate(dst_path)
    log.warning("database restored from %s (safety copy: %s)", name, safety)
    return {"restored": name, "safety_backup": safety.name if safety else None, "migrations": applied}


LAST_RECOVERY: dict | None = None


def recover_if_damaged(path: Path | None = None) -> dict | None:
    """At startup: if the database fails its integrity check, keep the damaged file aside and
    restore the newest backup that passes. Nothing is deleted."""
    global LAST_RECOVERY
    p = path or config.DB_PATH
    if not p.exists():
        return None
    state = check(p)
    if state == "ok":
        return None
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    kept = p.with_name(f"library.damaged-{stamp}.db")
    for suffix in ("", "-wal", "-shm"):
        f = p.with_name(p.name + suffix)
        if f.exists():
            f.rename(kept.with_name(kept.name + suffix))
    good = next((b for b in backups() if check(config.BACKUP_DIR / b["name"]) == "ok"), None)
    if good is not None:
        src = sqlite3.connect(f"file:{config.BACKUP_DIR / good['name']}?mode=ro", uri=True)
        dst = sqlite3.connect(p)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
    LAST_RECOVERY = {"at": datetime.now().isoformat(sep=" ", timespec="seconds"), "problem": state,
                     "damaged_copy": str(kept), "restored_from": good["name"] if good else None,
                     "restored_backup_created": good["created"] if good else None}
    log.error("database failed its integrity check (%s); kept at %s; restored from %s", state, kept,
              good["name"] if good else "nothing (no good backup: starting empty)")
    return LAST_RECOVERY


def daily_backup() -> Path | None:
    """One automatic backup a day (at engine start), on top of the ones taken before risky steps."""
    newest = max((p.stat().st_mtime for p in config.BACKUP_DIR.glob("library-*.db")), default=0)
    if datetime.now().timestamp() - newest < 24 * 3600:
        return None
    return backup("daily")


def repoint_moved_paths(path: Path | None = None) -> int:
    """After the data folder moved from the old app name to ARC (config.move_legacy), point the
    Rekordbox import history at the snapshots' new place. Only that history stores full paths."""
    moves = [m.split(" -> ") for m in config.MOVED if " -> " in m]
    if not moves:
        return 0
    n = 0
    with session(path) as c:
        for old, new in moves:
            n += c.execute("UPDATE rb_imports SET snapshot_path = ? || substr(snapshot_path, ?) WHERE snapshot_path LIKE ? || '/%'",
                           (new, len(old) + 1, old)).rowcount
        c.commit()
    return n
