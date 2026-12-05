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
