"""Library tidying: the lossless check summary, and removing duplicates you choose.

Removing a duplicate moves its file to the macOS Trash (NSFileManager, the same call Finder uses
for the Trash); it is never deleted outright, and the app can put it back while it is in the Trash. Before anything moves:
* the database is backed up;
* every group keeps at least one copy (refused otherwise);
* set positions, crate entries, rating, tags and hot cues move to the copy you keep (when it has none);
* the track row is kept and marked missing; Restore moves the file back and un-marks it.
Rekordbox is not touched: a removed file that is in your Rekordbox collection shows there as
missing; the plan warns about that before you confirm.
"""
from __future__ import annotations

import os
import sqlite3
from pathlib import Path

from . import db, explorer, library

QUALITY_RANK = {"genuine": 6, "inconclusive": 5, None: 5, "upsampled": 4, "padded": 4, "suspect": 3,
                "lossy_source": 2, "lossy": 1}
VERDICT_LABEL = {
    "genuine": "no lossy traces", "lossy_source": "made from a lossy file", "suspect": "possibly from a lossy file",
    "upsampled": "upsampled", "padded": "padded bit depth", "inconclusive": "can't judge", "lossy": "lossy format",
}


# ------------------------------------------------------------------ quality ---
def quality_summary(conn: sqlite3.Connection) -> dict:
    counts = {r[0]: r[1] for r in conn.execute(
        "SELECT q.verdict, COUNT(*) FROM track_quality q JOIN tracks t ON t.id=q.track_id WHERE t.missing=0 GROUP BY q.verdict")}
    total = conn.execute("SELECT COUNT(*) FROM tracks WHERE missing=0 AND scan_error IS NULL").fetchone()[0]
    flagged = [dict(r) for r in conn.execute(
        "SELECT f.id, f.e_title AS title, f.e_artist AS artist, f.rel_path, f.format, f.sample_rate, f.bit_depth, f.bitrate, "
        "q.verdict, q.confidence, q.note, q.cutoff_hz, q.cliff_db, q.content_top_hz, q.bits_used "
        "FROM track_quality q JOIN track_effective f ON f.id=q.track_id "
        "WHERE f.missing=0 AND (q.verdict IN ('lossy_source', 'suspect', 'upsampled', 'padded') OR q.flags LIKE '%reencoded%') "
        "ORDER BY CASE q.verdict WHEN 'lossy_source' THEN 0 WHEN 'suspect' THEN 1 ELSE 2 END, q.cutoff_hz")]
    return {"counts": counts, "checked": sum(counts.values()), "total": total, "flagged": flagged, "labels": VERDICT_LABEL}


def track_quality(conn: sqlite3.Connection, tid: int) -> dict | None:
    r = conn.execute("SELECT * FROM track_quality WHERE track_id=?", (tid,)).fetchone()
    if r is None:
        return None
    d = dict(r)
    d["label"] = VERDICT_LABEL.get(d["verdict"], d["verdict"])
    d["flags"] = d["flags"].split(",") if d["flags"] else []
    return d


# --------------------------------------------------------------- duplicates ---
def _details(conn: sqlite3.Connection, ids: list[int]) -> dict[int, dict]:
    if not ids:
        return {}
    qs = ",".join("?" * len(ids))
    rows = conn.execute(f"""
        SELECT f.id, f.path, f.rel_path, f.e_title AS title, f.e_artist AS artist, f.format, f.sample_rate, f.bit_depth,
               f.bitrate, f.file_size, f.duration, f.missing, f.bpm, f.key,
               q.verdict AS quality, q.confidence AS quality_confidence, q.note AS quality_note,
               u.rating,
               (SELECT COUNT(*) FROM set_slots s WHERE s.track_id=f.id) AS in_sets,
               (SELECT COUNT(*) FROM crate_tracks c WHERE c.track_id=f.id) AS in_crates,
               (SELECT COUNT(*) FROM hot_cues h WHERE h.track_id=f.id) AS hot_cues,
               (SELECT COUNT(*) FROM track_tags g WHERE g.track_id=f.id) AS tags,
               (SELECT play_count FROM rb_tracks r WHERE r.track_id=f.id LIMIT 1) AS rb_play_count,
               EXISTS(SELECT 1 FROM rb_tracks r WHERE r.track_id=f.id) AS in_rekordbox
        FROM track_full f
        LEFT JOIN track_quality q ON q.track_id=f.id
        LEFT JOIN track_user u ON u.track_id=f.id
        WHERE f.id IN ({qs})""", ids).fetchall()
    return {r["id"]: dict(r) for r in rows}


def keep_score(t: dict) -> tuple:
    """Higher is better: real lossless first, then resolution, then what you already use."""
    lossless = (t["format"] or "").lower() in ("flac", "wav", "aif", "aiff", "alac")
    q = QUALITY_RANK.get(t.get("quality"), 5)
    if not lossless and q > 1:
        q = 1
    res = (t["sample_rate"] or 0) * (t["bit_depth"] or 16) if q >= 5 else 0
    return (q, (t["bitrate"] or 0) if not lossless else 0, res, t["in_rekordbox"], t["in_sets"] + t["in_crates"],
            t["hot_cues"], t["rating"] or 0, -(t["id"]))


def _why(best: dict, others: list[dict]) -> str:
    q = best.get("quality")
    bits = []
    if q == "genuine":
        bits.append("lossless with no lossy traces")
    elif (best["format"] or "").lower() in ("flac", "wav", "aif", "aiff"):
        bits.append("lossless format")
    if best["sample_rate"] and any((o["sample_rate"] or 0) < best["sample_rate"] for o in others):
        bits.append(f"higher resolution ({best['sample_rate'] / 1000:g} kHz)")
    if best["in_rekordbox"] and not all(o["in_rekordbox"] for o in others):
        bits.append("in your Rekordbox collection")
    if best["in_sets"] + best["in_crates"] and not any(o["in_sets"] + o["in_crates"] for o in others):
        bits.append("used in your sets/crates")
    return ", ".join(bits) or "first of identical copies"


def review(conn: sqlite3.Connection) -> dict:
    """All duplicate groups that may be removed, with a suggested copy to keep in each.
    Versions that are different mixes are not offered: only the same recording."""
    raw: list[tuple[str, str, list[int], float | None]] = []
    for g in library.duplicates(conn)["groups"]:
        basis = {"exact audio": "same decoded audio (FLAC checksum)", "identical file": "byte-identical files",
                 "probable": "same artist and title, length within 3 s: check they are the same master"}[g["kind"]]
        raw.append((g["kind"], basis, [t["id"] for t in g["tracks"]], None))
    for g in explorer.near_duplicates(conn)["groups"]:
        if g["kind"] == "same audio" or (g["kind"] == "versions" and g.get("verdict") == "same recording"):
            raw.append(("same recording", "near-identical sound, same tempo and key", [t["id"] for t in g["tracks"]], g.get("similarity")))
    det = _details(conn, sorted({i for _, _, ids, _ in raw for i in ids}))
    title = lambda i: library._norm(det[i]["title"]) if i in det else None   # noqa: E731
    groups, seen = [], []
    for kind, basis, ids, sim in raw:
        s = set(ids)
        if any(s <= x["ids"] for x in seen):
            continue
        over = next((x for x in seen if s & x["ids"]), None)
        if over is not None:
            # Overlapping evidence is merged only when every title is the same once normalised:
            # never let a sound-alike match pull a different mix into a group you may delete from.
            if len({title(i) for i in s | over["ids"]}) == 1:
                over["ids"] |= s
                over["kinds"].append(kind)
            continue
        seen.append({"ids": s, "kinds": [kind], "basis": basis, "similarity": sim})
    for x in seen:
        ts = [det[i] for i in x["ids"] if i in det and not det[i]["missing"]]
        if len(ts) < 2:
            continue
        durs = [t["duration"] or 0 for t in ts]
        if x["kinds"][0] == "same recording" and max(durs) - min(durs) > 3:
            continue                             # sounds alike but a different length: an edit, not a copy
        ts.sort(key=keep_score, reverse=True)
        best = ts[0]
        kind = x["kinds"][0] if len(set(x["kinds"])) == 1 else " + ".join(dict.fromkeys(x["kinds"]))
        groups.append({"key": min(x["ids"]), "kind": kind, "basis": x["basis"], "similarity": x["similarity"],
                       "certain": x["kinds"][0] in ("exact audio", "identical file"),
                       "keep": best["id"], "why": _why(best, ts[1:]), "tracks": ts,
                       "reclaim": sum(t["file_size"] or 0 for t in ts[1:])})
    groups.sort(key=lambda g: (not g["certain"], -(g["reclaim"])))
    return {"groups": groups, "count": len(groups), "reclaimable": sum(g["reclaim"] for g in groups),
            "labels": VERDICT_LABEL}


def plan(conn: sqlite3.Connection, remove: list[int]) -> dict:
    """What removing these files would do, without doing it. Raises ValueError if unsafe."""
    remove = list(dict.fromkeys(int(i) for i in remove))
    if not remove:
        raise ValueError("choose at least one file to remove")
    rv = review(conn)
    group_of = {t["id"]: g for g in rv["groups"] for t in g["tracks"]}
    items, problems = [], []
    rm = set(remove)
    for tid in remove:
        g = group_of.get(tid)
        if g is None:
            problems.append(f"track {tid} is not in a duplicate group")
            continue
        left = [t for t in g["tracks"] if t["id"] not in rm]
        if not left:
            problems.append(f"every copy of “{g['tracks'][0]['title']}” is selected: keep at least one")
            continue
        keep = next((t for t in left if t["id"] == g["keep"]), left[0])
        t = next(t for t in g["tracks"] if t["id"] == tid)
        warn = []
        if t["in_rekordbox"]:
            warn.append(f"in your Rekordbox collection (played {t['rb_play_count'] or 0}×): Rekordbox will show it as "
                        "missing; relink it to the kept file there, or remove it from Rekordbox")
        if t["in_sets"]:
            warn.append(f"in {t['in_sets']} set position(s): they will use the kept copy")
        if t["in_crates"]:
            warn.append(f"in {t['in_crates']} crate(s): the kept copy takes its place")
        if t["hot_cues"]:
            warn.append(f"{t['hot_cues']} hot cue(s): " + ("moved to the kept copy" if not keep["hot_cues"]
                                                          else "the kept copy has its own, so these are dropped"))
        if not g["certain"]:
            warn.append("not byte- or checksum-identical: listen first if unsure")
        items.append({"id": tid, "path": t["path"], "rel_path": t["rel_path"], "title": t["title"], "artist": t["artist"],
                      "size": t["file_size"], "format": t["format"], "quality": t["quality"],
                      "keep": {"id": keep["id"], "rel_path": keep["rel_path"], "format": keep["format"]},
                      "warnings": warn})
    if problems:
        raise ValueError("; ".join(problems))
    return {"items": items, "files": len(items), "bytes": sum(i["size"] or 0 for i in items),
            "in_rekordbox": sum(1 for i in items if any("Rekordbox" in w for w in i["warnings"]))}


def _to_trash(path: str) -> str:
    """macOS's own move-to-Trash (no permission prompt). Returns where the file is now."""
    from .macos import move_to_trash
    out = move_to_trash(path)
    if os.path.exists(path):
        raise RuntimeError("the file is still there after moving it to the Trash")
    return out


def _carry_over(conn: sqlite3.Connection, old: int, new: int) -> None:
    conn.execute("UPDATE set_slots SET track_id=? WHERE track_id=?", (new, old))
    conn.execute("UPDATE OR IGNORE crate_tracks SET track_id=? WHERE track_id=?", (new, old))
    conn.execute("DELETE FROM crate_tracks WHERE track_id=?", (old,))
    conn.execute("INSERT OR IGNORE INTO track_tags(track_id, tag_id, source, confidence) "
                 "SELECT ?, tag_id, source, confidence FROM track_tags WHERE track_id=?", (new, old))
    if conn.execute("SELECT rating FROM track_user WHERE track_id=?", (new,)).fetchone() in (None, (None,)):
        r = conn.execute("SELECT rating FROM track_user WHERE track_id=?", (old,)).fetchone()
        if r and r[0] is not None:
            conn.execute("INSERT INTO track_user(track_id, rating) VALUES (?, ?) "
                         "ON CONFLICT(track_id) DO UPDATE SET rating=excluded.rating", (new, r[0]))
    if not conn.execute("SELECT 1 FROM hot_cues WHERE track_id=?", (new,)).fetchone():
        conn.execute("UPDATE hot_cues SET track_id=? WHERE track_id=?", (new, old))


def trash(conn: sqlite3.Connection, remove: list[int]) -> dict:
    p = plan(conn, remove)
    conn.commit()
    backup = db.backup("before-removing-duplicates")
    done, failed = [], []
    for it in p["items"]:
        path = it["path"]
        try:
            st = Path(path).stat()
        except OSError:
            failed.append({"id": it["id"], "path": path, "error": "file is no longer there"})
            continue
        if it["size"] and st.st_size != it["size"]:
            failed.append({"id": it["id"], "path": path, "error": "file changed since the last scan: rescan first"})
            continue
        try:
            where = _to_trash(path)
        except Exception as ex:
            failed.append({"id": it["id"], "path": path, "error": str(ex)})
            continue
        _carry_over(conn, it["id"], it["keep"]["id"])
        conn.execute("UPDATE tracks SET missing=1 WHERE id=?", (it["id"],))
        conn.execute("INSERT INTO trash_log(track_id, path, kept_id, size, reason, trash_path) VALUES (?,?,?,?, 'duplicate', ?)",
                     (it["id"], path, it["keep"]["id"], it["size"], where))
        conn.commit()
        done.append(it)
    return {"moved": len(done), "bytes": sum(i["size"] or 0 for i in done), "failed": failed,
            "backup": backup.name if backup else None, "items": done}


def trash_history(conn: sqlite3.Connection, limit: int = 200) -> list[dict]:
    out = []
    for r in conn.execute("SELECT * FROM trash_log ORDER BY id DESC LIMIT ?", (limit,)):
        d = dict(r)
        d["in_trash"] = bool(d["trash_path"]) and os.path.exists(d["trash_path"])
        d["back"] = os.path.exists(d["path"])
        d["can_restore"] = d["in_trash"] and not d["back"] and not d["restored_at"]
        out.append(d)
    return out


def restore(conn: sqlite3.Connection, log_ids: list[int]) -> dict:
    """Move removed files back from the Trash to where they were. Set positions and other data that moved
    to the kept copy stay there."""
    done, failed = [], []
    for lid in log_ids:
        r = conn.execute("SELECT * FROM trash_log WHERE id=?", (lid,)).fetchone()
        if r is None:
            failed.append({"id": lid, "error": "unknown entry"})
            continue
        if r["restored_at"]:
            failed.append({"id": lid, "error": "already restored"})
            continue
        if not r["trash_path"] or not os.path.exists(r["trash_path"]):
            failed.append({"id": lid, "error": "no longer in the Trash (emptied or moved)"})
            continue
        if os.path.exists(r["path"]):
            failed.append({"id": lid, "error": "a file already exists at the original place"})
            continue
        dest = Path(r["path"])
        if not dest.parent.exists():
            failed.append({"id": lid, "error": f"folder {dest.parent} no longer exists"})
            continue
        os.rename(r["trash_path"], r["path"])
        conn.execute("UPDATE trash_log SET restored_at=datetime('now','localtime') WHERE id=?", (lid,))
        if r["track_id"] is not None:
            conn.execute("UPDATE tracks SET missing=0 WHERE id=?", (r["track_id"],))
        conn.commit()
        done.append(lid)
    return {"restored": len(done), "failed": failed}
