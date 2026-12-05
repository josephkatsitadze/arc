"""Phase 8: Rekordbox import (XML), export (M3U8, Rekordbox XML), USB check, backups and recovery.

Uses the synthetic library from the transition tests (known grids), plus a hand-written
rekordbox.xml whose beat grid is shifted by a known amount from ours.
"""
from __future__ import annotations

import importlib
import shutil
import sqlite3
from pathlib import Path
from urllib.parse import quote

import numpy as np
import pytest

from test_transitions import lib  # noqa: F401  (fixture)


@pytest.fixture()
def mods(lib, tmp_path):  # noqa: F811
    db, tr, _ = lib
    from djint import export, rekordbox
    importlib.reload(rekordbox)
    importlib.reload(export)
    with db.session() as c:
        c.execute("INSERT INTO sets(id, name, brief_json) VALUES (1, 'Night One', '{}')")
        for i, t in enumerate([1, 2, 4]):
            c.execute("INSERT INTO set_slots(set_id, idx, track_id) VALUES (1, ?, ?)", (i, t))
        c.execute("INSERT INTO set_slots(set_id, idx, track_id) VALUES (1, 3, NULL)")  # empty slot is skipped
    return db, export, rekordbox


def _rb_xml(tmp_path: Path, db, shift_ms: float, downbeat_beat: int = 1) -> Path:
    """A rekordbox.xml for tracks 1 and 2 (track 2 renamed so it only matches by name+size),
    with grids = ours + shift_ms, and a playlist."""
    with db.session() as c:
        rows = {r["id"]: dict(r) for r in c.execute("SELECT t.id, t.path, a.bpm FROM tracks t JOIN track_analysis a ON a.track_id=t.id")}
    first = {1: 0.30, 2: 0.70}
    tracks = []
    for tid in (1, 2):
        p = Path(rows[tid]["path"])
        loc = p if tid == 1 else p.with_name("elsewhere") / p.name   # moved folder: name match
        size = p.stat().st_size
        inizio = first[tid] + shift_ms / 1000 - (downbeat_beat - 1) * 60 / rows[tid]["bpm"]
        tracks.append(
            f'<TRACK TrackID="{100 + tid}" Name="T{tid}" Artist="Act" Size="{size}" TotalTime="90" AverageBpm="{rows[tid]["bpm"]:.2f}" '
            f'Tonality="Am" Rating="204" PlayCount="7" Location="file://localhost{quote(str(loc))}">'
            f'<TEMPO Inizio="{inizio:.4f}" Bpm="{rows[tid]["bpm"]:.2f}" Metro="4/4" Battito="1"/>'
            f'<POSITION_MARK Name="drop" Type="0" Start="12.000" Num="-1"/>'
            f'<POSITION_MARK Name="" Type="0" Start="1.000" Num="0" Red="40" Green="226" Blue="20"/>'
            f'</TRACK>')
    tracks.append('<TRACK TrackID="999" Name="Not here" Location="file://localhost/nowhere/x.flac"/>')
    xml = (f'<?xml version="1.0" encoding="UTF-8"?><DJ_PLAYLISTS Version="1.0.0"><PRODUCT Name="rekordbox"/>'
           f'<COLLECTION Entries="3">{"".join(tracks)}</COLLECTION><PLAYLISTS><NODE Type="0" Name="ROOT" Count="1">'
           f'<NODE Type="0" Name="Gigs" Count="1"><NODE Name="Friday" Type="1" KeyType="0" Entries="3">'
           f'<TRACK Key="102"/><TRACK Key="999"/><TRACK Key="101"/></NODE></NODE></NODE></PLAYLISTS></DJ_PLAYLISTS>')
    out = tmp_path / "rekordbox.xml"
    out.write_text(xml)
    return out


def test_xml_import_matches_tracks_and_measures_our_grid(mods, tmp_path):
    db, _, rb = mods
    x = _rb_xml(tmp_path, db, shift_ms=-18.0)
    with db.session() as c:
        s = rb.import_from(c, "xml", str(x))
        assert s["last"]["tracks"] == 3 and s["last"]["matched"] == 2 and s["unmatched_count"] == 1
        t1, t2 = rb.track_info(c, 1), rb.track_info(c, 2)
        assert t1["match"] == "path" and t2["match"] == "name"
        assert t1["rating"] == 4 and t1["play_count"] == 7 and t1["key"] == "8A"
        assert {q["kind"] for q in t1["cues"]} == {"memory", "hot"}
        hot = next(q for q in t1["cues"] if q["kind"] == "hot")
        assert hot["num"] == 0 and hot["color"] == "#28e214"
        # ours = Rekordbox's + 18 ms on every beat
        assert t1["grid_offset_ms"] == pytest.approx(18.0, abs=0.5)
        assert t1["grid_bar_match"] == pytest.approx(1.0)
        assert s["compare"]["grid"]["n"] == 2 and s["compare"]["bpm"]["equal"] == 2
        pls = rb.playlists(c)
        friday = next(p for p in pls if p["name"] == "Friday")
        assert friday["n"] == 3 and friday["matched"] == 2          # 999 is in Rekordbox but not in this library
        assert [r["track_id"] for r in rb.playlist_tracks(c, friday["rb_id"])] == [2, None, 1]
        made = rb.to_crate(c, friday["rb_id"])
        order = [r[0] for r in c.execute("SELECT track_id FROM crate_tracks WHERE crate_id=? ORDER BY position", (made["crate"]["id"],))]
        assert order == [2, 1]


def test_disagreeing_downbeat_is_detected(mods, tmp_path):
    db, _, rb = mods
    x = _rb_xml(tmp_path, db, shift_ms=0.0, downbeat_beat=2)   # Rekordbox counts our downbeats as beat 2
    with db.session() as c:
        rb.import_from(c, "xml", str(x))
        assert rb.track_info(c, 1)["grid_bar_match"] == pytest.approx(0.0)


def test_not_a_rekordbox_file(mods, tmp_path):
    db, _, rb = mods
    bad = tmp_path / "x.xml"
    bad.write_text("<foo/>")
    with db.session() as c, pytest.raises(ValueError):
        rb.import_from(c, "xml", str(bad))


def test_m3u8_and_existing_file_is_kept(mods, tmp_path):
    db, ex, _ = mods
    out = tmp_path / "night.m3u8"
    out.write_text("old")
    with db.session() as c:
        r = ex.export_m3u8(c, "set:1", str(out))
    text = out.read_text().splitlines()
    assert text[0] == "#EXTM3U" and text[1] == "#PLAYLIST:Night One"
    assert [l for l in text if not l.startswith("#")] == [str(tmp_path / f"t{i}.wav") for i in (1, 2, 4)]
    assert Path(r["backup"]).read_text() == "old"


def test_rekordbox_xml_round_trip_with_mix_cues(mods, tmp_path):
    db, ex, rb = mods
    # put a space and a non-ASCII character in one path
    with db.session() as c:
        old = Path(c.execute("SELECT path FROM tracks WHERE id=2").fetchone()[0])
        new = old.with_name("Café Track 2.wav")
        shutil.copy(old, new)
        c.execute("UPDATE tracks SET path=? WHERE id=2", (str(new),))
        out = tmp_path / "night.xml"
        r = ex.export_xml(c, ["set:1"], str(out))
    assert r["tracks"] == 3 and not r["missing"]
    assert r["cues"] == 4                       # out+in for 1->2 and 2->4
    back = rb.read_xml(out)
    paths = {t["path"] for t in back["tracks"].values()}
    assert str(new) in paths
    pl = next(p for p in back["playlists"] if p["kind"] == "playlist")
    assert pl["name"] == "Night One" and pl["tracks"] == ["1", "2", "4"]
    t2 = back["tracks"]["2"]
    assert t2["bpm"] == pytest.approx(126.0) and t2["key"] == "8A"
    assert sorted(q["name"].split(" ")[1] for q in t2["cues"]) == ["in", "out"]
    # the mix-out cue on track 1 sits on one of its downbeats (our grid; no Rekordbox import here)
    t1_out = next(q for q in back["tracks"]["1"]["cues"])
    period = 60 / 128.0
    assert ((t1_out["start"] - 0.30) / (4 * period)) % 1 == pytest.approx(0, abs=0.002)
    assert all(not el.get("_times") for el in back["tracks"].values() if el.get("_times") is None)
    assert "TEMPO" not in out.read_text()       # grid export is off by default


def test_mix_cues_move_onto_rekordbox_grid(mods, tmp_path):
    db, ex, rb = mods
    x = _rb_xml(tmp_path, db, shift_ms=-25.0)
    with db.session() as c:
        rb.import_from(c, "xml", str(x))
        r = ex.export_xml(c, ["set:1"], str(tmp_path / "n.xml"))
    moved = {q["track_id"]: q["moved_ms"] for q in r["cue_list"] if q["track_id"] in (1, 2)}
    assert moved[1] == pytest.approx(-25.0, abs=0.5) and moved[2] == pytest.approx(-25.0, abs=0.5)


def test_refuses_rekordbox_folder_and_wrong_extension(mods, tmp_path):
    db, ex, _ = mods
    with db.session() as c:
        with pytest.raises(ValueError):
            ex.export_xml(c, ["set:1"], str(Path.home() / "Library" / "Pioneer" / "rekordbox" / "x.xml"))
        with pytest.raises(ValueError):
            ex.export_xml(c, ["set:1"], str(tmp_path / "x.db"))


def test_usb_check_flags_formats(mods):
    db, ex, _ = mods
    with db.session() as c:
        c.execute("UPDATE tracks SET format='wav', sample_rate=44100, bit_depth=16")
        c.execute("UPDATE tracks SET sample_rate=88200 WHERE id=2")
        c.execute("UPDATE tracks SET format='ogg' WHERE id=4")
        r = ex.usb_check(c, "set:1")
    lv = {t["id"]: t["level"] for t in r["tracks"]}
    assert lv == {1: "ok", 2: "check", 4: "problem"}


def test_restore_and_automatic_recovery(mods):
    db, _, _ = mods
    from djint import config
    with db.session() as c:
        c.execute("UPDATE sets SET name='Before' WHERE id=1")
    b = db.backup("test")
    with db.session() as c:
        c.execute("UPDATE sets SET name='After' WHERE id=1")
    res = db.restore(b.name)
    assert res["safety_backup"]
    with db.session() as c:
        assert c.execute("SELECT name FROM sets WHERE id=1").fetchone()[0] == "Before"
    # damage the database file; startup recovery keeps it aside and restores the newest good backup
    db.backup("good")
    data = bytearray(config.DB_PATH.read_bytes())
    data[100:4096 * 3] = b"\x00" * (4096 * 3 - 100)
    for s in ("-wal", "-shm"):
        Path(str(config.DB_PATH) + s).unlink(missing_ok=True)
    config.DB_PATH.write_bytes(bytes(data))
    assert db.check() != "ok"
    rec = db.recover_if_damaged()
    assert rec and rec["restored_from"] and Path(rec["damaged_copy"]).exists()
    assert db.check() == "ok"
    with db.session() as c:
        assert c.execute("SELECT name FROM sets WHERE id=1").fetchone()[0] == "Before"
    assert db.recover_if_damaged() is None
    with pytest.raises(ValueError):
        db.restore("../library.db")
