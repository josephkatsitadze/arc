"""Scanner tests on real (synthesised) audio files encoded by FFmpeg."""
from __future__ import annotations

import hashlib
import importlib
import os
import shutil
import subprocess
from pathlib import Path

import pytest


def _make(path: Path, title: str, artist: str, freq: int = 440, secs: int = 3, fmt_args=()):
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"sine=frequency={freq}:duration={secs}",
         "-metadata", f"title={title}", "-metadata", f"artist={artist}", "-metadata", "genre=Hypnotic Techno",
         *fmt_args, str(path)],
        check=True,
    )


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("DJINT_HOME", str(tmp_path / "home"))
    from djint import config, db, library, scanner
    for m in (config, db, scanner, library):
        importlib.reload(m)
    config.ensure_dirs()
    db.migrate()
    music = tmp_path / "music"
    _make(music / "a" / "one.flac", "One", "Artist A", 440)
    _make(music / "a" / "two.flac", "Two", "Artist B", 550, fmt_args=("-sample_fmt", "s32"))
    _make(music / "b" / "three.mp3", "Three", "Artist C", 660)
    _make(music / "b" / "four.aiff", "Four", "Artist D", 770)
    shutil.copy(music / "a" / "one.flac", music / "b" / "one copy.flac")
    with db.session() as c:
        c.execute("INSERT INTO library_folders(path) VALUES (?)", (str(music),))
    return config, db, library, scanner, music


def test_scan_reads_metadata_and_never_writes(env):
    config, db, library, scanner, music = env
    before = {p: (_sha(p), p.stat().st_mtime) for p in music.rglob("*") if p.is_file()}
    p = scanner.Scanner().run()
    assert p.state == "done" and p.total == 5 and p.new == 5 and p.errors == 0
    after = {p: (_sha(p), p.stat().st_mtime) for p in music.rglob("*") if p.is_file()}
    assert before == after, "music files must never be modified"
    with db.session() as c:
        rows = {r["title"]: dict(r) for r in c.execute("SELECT * FROM track_effective")}
    assert rows["One"]["e_artist"] == "Artist A"
    assert rows["One"]["format"] == "flac" and rows["One"]["sample_rate"] == 44100
    assert rows["Two"]["bit_depth"] == 24  # flac s32 input stored as 24-bit
    assert abs(rows["Three"]["duration"] - 3) < 0.2
    assert rows["Four"]["format"] == "aiff"  # title came from the native AIFF NAME chunk via ffprobe (no ID3)


def test_incremental_moved_missing_and_duplicates(env):
    config, db, library, scanner, music = env
    scanner.Scanner().run()
    p = scanner.Scanner().run()
    assert p.unchanged == 5 and p.new == 0 and p.updated == 0

    with db.session() as c:
        tid = c.execute("SELECT id FROM tracks WHERE title='Three'").fetchone()[0]
    os.rename(music / "b" / "three.mp3", music / "a" / "three renamed.mp3")
    (music / "b" / "four.aiff").unlink()
    p = scanner.Scanner().run()
    assert p.moved == 1 and p.missing == 1
    with db.session() as c:
        assert c.execute("SELECT path FROM tracks WHERE id=?", (tid,)).fetchone()[0].endswith("three renamed.mp3")
        dups = library.duplicates(c)
    kinds = [g["kind"] for g in dups["groups"]]
    assert "exact audio" in kinds  # one.flac and its copy share the FLAC audio MD5


def test_overrides_do_not_touch_scanned_values(env):
    config, db, library, scanner, music = env
    scanner.Scanner().run()
    with db.session() as c:
        tid = c.execute("SELECT id FROM tracks WHERE title='One'").fetchone()[0]
        library.set_override(c, tid, "genre", "Deep Techno")
        t = library.get_track(c, tid)
        assert t["e_genre"] == "Deep Techno" and t["genre"] == "Hypnotic Techno"
        with pytest.raises(ValueError):
            library.set_override(c, tid, "path", "/etc/passwd")
    scanner.Scanner().run()  # rescan keeps overrides
    with db.session() as c:
        assert library.get_track(c, tid)["e_genre"] == "Deep Techno"
