"""Moving the data folder from the app's old name (DJ Intelligence) to ARC's."""
from __future__ import annotations

import os

import pytest

from djint import config


def test_old_folder_moves_with_everything_in_it(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "MOVED", [])
    old, new = tmp_path / "DJ Intelligence", tmp_path / "ARC DJ"
    (old / "backups").mkdir(parents=True)
    (old / "library.db").write_bytes(b"db")
    (old / "backups" / "b.db").write_bytes(b"bk")
    assert config.move_legacy(new, old) == new
    assert not old.exists() and (new / "library.db").read_bytes() == b"db" and (new / "backups" / "b.db").exists()
    assert config.MOVED == [f"{old} -> {new}"]


def test_existing_arc_folder_is_never_merged_or_overwritten(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "MOVED", [])
    old, new = tmp_path / "DJ Intelligence", tmp_path / "ARC DJ"
    old.mkdir(); (old / "library.db").write_bytes(b"old")
    new.mkdir(); (new / "library.db").write_bytes(b"new")
    assert config.move_legacy(new, old) == new
    assert (old / "library.db").read_bytes() == b"old" and (new / "library.db").read_bytes() == b"new" and config.MOVED == []


def test_fresh_install_uses_arc(tmp_path):
    assert config.move_legacy(tmp_path / "ARC DJ", tmp_path / "DJ Intelligence") == tmp_path / "ARC DJ"


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores folder permissions")
def test_failed_move_keeps_using_the_old_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "MOVED", [])
    parent = tmp_path / "Application Support"
    old = parent / "DJ Intelligence"
    old.mkdir(parents=True); (old / "library.db").write_bytes(b"db")
    parent.chmod(0o500)                      # the rename is refused
    try:
        assert config.move_legacy(parent / "ARC DJ", old) == old
        assert (old / "library.db").exists() and config.MOVED[0].startswith("kept ")
    finally:
        parent.chmod(0o700)


def test_tests_never_touch_the_real_folder():
    # conftest.py sets DJINT_HOME before anything imports the engine, so the real ~/Library folders are left alone
    assert os.environ.get("DJINT_HOME") and "Library" not in str(config.DATA_DIR) and config.MOVED == []


def test_rekordbox_history_points_at_the_moved_snapshots(tmp_path, monkeypatch):
    import importlib
    monkeypatch.setenv("DJINT_HOME", str(tmp_path))
    importlib.reload(config)
    from djint import db
    importlib.reload(db)
    db.migrate()
    old = "/Users/x/Library/Application Support/DJ Intelligence"
    new = "/Users/x/Library/Application Support/ARC"
    with db.session() as c:
        c.execute("INSERT INTO rb_imports(source, source_path, snapshot_path, tracks, matched, playlists, cues, grids, notes_json, imported_at) "
                  "VALUES ('master.db', '/rb/master.db', ?, 1, 1, 0, 0, 0, '[]', '2026-12-06')", (old + "/rekordbox/master-1.db",))
        c.commit()
    monkeypatch.setattr(config, "MOVED", [f"{old} -> {new}"])
    assert db.repoint_moved_paths() == 1
    with db.session() as c:
        assert c.execute("SELECT snapshot_path FROM rb_imports").fetchone()[0] == new + "/rekordbox/master-1.db"
