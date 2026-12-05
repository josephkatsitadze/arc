"""Your own data: custom tags, crates (manual and smart), ratings, and what you opened.
Stored only in the app database; music files are never written."""
from __future__ import annotations

import json
import sqlite3

TAG_COLORS = ["#ff5b1f", "#e8b84a", "#8fd19a", "#7f9cf5", "#c58af9", "#f28fb1", "#5fc9d6", "#b8b2a6"]


# ------------------------------------------------------------------- tags ---
def tags(conn: sqlite3.Connection) -> list[dict]:
    return [dict(r) for r in conn.execute("""
        SELECT t.id, t.name, t.color, t.kind, COUNT(tt.track_id) AS count
        FROM tags t LEFT JOIN track_tags tt ON tt.tag_id=t.id
        GROUP BY t.id ORDER BY t.name COLLATE NOCASE""")]


def create_tag(conn: sqlite3.Connection, name: str, color: str | None = None) -> dict:
    name = (name or "").strip()
    if not name or len(name) > 60:
        raise ValueError("a tag needs a name of 1-60 characters")
    if conn.execute("SELECT 1 FROM tags WHERE name=? COLLATE NOCASE", (name,)).fetchone():
        raise ValueError(f"a tag called '{name}' already exists")
    n = conn.execute("SELECT COUNT(*) FROM tags").fetchone()[0]
    cur = conn.execute("INSERT INTO tags(name, color, kind) VALUES (?, ?, 'custom')", (name, color or TAG_COLORS[n % len(TAG_COLORS)]))
    return {"id": cur.lastrowid, "name": name, "color": color or TAG_COLORS[n % len(TAG_COLORS)], "count": 0}


def update_tag(conn: sqlite3.Connection, tag_id: int, name: str | None = None, color: str | None = None) -> None:
    if name is not None:
        name = name.strip()
        if not name or len(name) > 60:
            raise ValueError("a tag needs a name of 1-60 characters")
        if conn.execute("SELECT 1 FROM tags WHERE name=? COLLATE NOCASE AND id!=?", (name, tag_id)).fetchone():
            raise ValueError(f"a tag called '{name}' already exists")
        conn.execute("UPDATE tags SET name=? WHERE id=?", (name, tag_id))
    if color is not None:
        conn.execute("UPDATE tags SET color=? WHERE id=?", (color, tag_id))


def delete_tag(conn: sqlite3.Connection, tag_id: int) -> None:
    conn.execute("DELETE FROM tags WHERE id=?", (tag_id,))


def tag_tracks(conn: sqlite3.Connection, tag_id: int, track_ids: list[int], remove: bool = False) -> int:
    if not conn.execute("SELECT 1 FROM tags WHERE id=?", (tag_id,)).fetchone():
        raise ValueError("no such tag")
    if remove:
        conn.executemany("DELETE FROM track_tags WHERE tag_id=? AND track_id=?", [(tag_id, t) for t in track_ids])
    else:
        conn.executemany("INSERT OR IGNORE INTO track_tags(track_id, tag_id, source) VALUES (?, ?, 'user')",
                         [(t, tag_id) for t in track_ids])
    return len(track_ids)


# ----------------------------------------------------------------- crates ---
def crates(conn: sqlite3.Connection) -> list[dict]:
    out = []
    for r in conn.execute("""SELECT c.*, COUNT(ct.track_id) AS count FROM crates c
                             LEFT JOIN crate_tracks ct ON ct.crate_id=c.id GROUP BY c.id ORDER BY c.name COLLATE NOCASE"""):
        d = dict(r)
        d["query"] = json.loads(d.pop("query_json") or "null")
        out.append(d)
    return out


def create_crate(conn: sqlite3.Connection, name: str, kind: str, query: dict | None = None) -> dict:
    name = (name or "").strip()
    if not name or len(name) > 80:
        raise ValueError("a crate needs a name of 1-80 characters")
    if kind not in ("manual", "smart"):
        raise ValueError("kind must be manual or smart")
    if kind == "smart" and not query:
        raise ValueError("a smart crate needs a saved query")
    cur = conn.execute("INSERT INTO crates(name, kind, query_json) VALUES (?, ?, ?)",
                       (name, kind, json.dumps(query) if query else None))
    return {"id": cur.lastrowid, "name": name, "kind": kind, "query": query, "count": 0}


def update_crate(conn: sqlite3.Connection, crate_id: int, name: str | None = None, query: dict | None = None) -> None:
    if name is not None:
        if not name.strip():
            raise ValueError("a crate needs a name")
        conn.execute("UPDATE crates SET name=?, updated_at=datetime('now') WHERE id=?", (name.strip(), crate_id))
    if query is not None:
        conn.execute("UPDATE crates SET query_json=?, updated_at=datetime('now') WHERE id=? AND kind='smart'",
                     (json.dumps(query), crate_id))


def delete_crate(conn: sqlite3.Connection, crate_id: int) -> None:
    conn.execute("DELETE FROM crates WHERE id=?", (crate_id,))


def crate_tracks(conn: sqlite3.Connection, crate_id: int, track_ids: list[int], remove: bool = False) -> int:
    row = conn.execute("SELECT kind FROM crates WHERE id=?", (crate_id,)).fetchone()
    if not row:
        raise ValueError("no such crate")
    if row["kind"] != "manual":
        raise ValueError("tracks are added to smart crates by their query, not by hand")
    if remove:
        conn.executemany("DELETE FROM crate_tracks WHERE crate_id=? AND track_id=?", [(crate_id, t) for t in track_ids])
    else:
        pos = conn.execute("SELECT COALESCE(MAX(position), 0) FROM crate_tracks WHERE crate_id=?", (crate_id,)).fetchone()[0]
        conn.executemany("INSERT OR IGNORE INTO crate_tracks(crate_id, track_id, position) VALUES (?, ?, ?)",
                         [(crate_id, t, pos + i + 1) for i, t in enumerate(track_ids)])
    conn.execute("UPDATE crates SET updated_at=datetime('now') WHERE id=?", (crate_id,))
    return len(track_ids)


# ---------------------------------------------------------- rating & opened ---
def set_rating(conn: sqlite3.Connection, track_id: int, rating: int | None) -> None:
    if rating is not None and not 0 <= rating <= 5:
        raise ValueError("rating must be 0-5")
    conn.execute("""INSERT INTO track_user(track_id, rating) VALUES (?, ?)
                    ON CONFLICT(track_id) DO UPDATE SET rating=excluded.rating, updated_at=datetime('now')""",
                 (track_id, rating))


def mark_opened(conn: sqlite3.Connection, track_id: int) -> None:
    conn.execute("""INSERT INTO track_user(track_id, opened_count, last_opened_at) VALUES (?, 1, datetime('now'))
                    ON CONFLICT(track_id) DO UPDATE SET opened_count=opened_count+1, last_opened_at=datetime('now'),
                    updated_at=datetime('now')""", (track_id,))


def track_user(conn: sqlite3.Connection, track_id: int) -> dict:
    u = conn.execute("SELECT rating, opened_count, last_opened_at FROM track_user WHERE track_id=?", (track_id,)).fetchone()
    return {
        "rating": u["rating"] if u else None,
        "opened_count": u["opened_count"] if u else 0,
        "tags": [dict(r) for r in conn.execute(
            "SELECT t.id, t.name, t.color FROM track_tags tt JOIN tags t ON t.id=tt.tag_id WHERE tt.track_id=? ORDER BY t.name", (track_id,))],
        "crates": [dict(r) for r in conn.execute(
            "SELECT c.id, c.name FROM crate_tracks ct JOIN crates c ON c.id=ct.crate_id WHERE ct.track_id=? ORDER BY c.name", (track_id,))],
    }
