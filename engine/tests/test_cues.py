"""Hot cue editor: beat snapping (our grid and Rekordbox's), storage, copy from Rekordbox, XML export."""
from __future__ import annotations

import importlib

import numpy as np

import pytest

from test_export import _rb_xml, mods  # noqa: F401  (fixtures)
from test_transitions import lib  # noqa: F401


@pytest.fixture()
def hc(mods):  # noqa: F811
    db, ex, rb = mods
    from djint import cues
    importlib.reload(cues)
    return db, ex, rb, cues


PERIOD = 60 / 128.0          # track 1: 128 BPM, first downbeat 0.30 s (synthetic library)


def test_snaps_to_our_beats_and_bars(hc):
    db, _, _, cues = hc
    with db.session() as c:
        g = cues.grid(c, 1)
        assert g["source"] == "ours" and g["bpm"] == pytest.approx(128, abs=0.1)
        st = cues.set_cue(c, 1, 0, 0.30 + 5 * PERIOD + 0.08)              # near beat 6
        a = st["hot"][0]
        assert a["pad"] == "A" and a["start"] == pytest.approx(0.30 + 5 * PERIOD, abs=0.002) and a["grid"] == "ours"
        st = cues.set_cue(c, 1, 1, 0.30 + 5 * PERIOD + 0.08, snap_mode="bar")   # nearest downbeat is beat 5 (bar 2)
        assert st["hot"][1]["start"] == pytest.approx(0.30 + 4 * PERIOD, abs=0.002)
        st = cues.set_cue(c, 1, 2, 10.123, snap_mode="off")
        assert st["hot"][2]["start"] == pytest.approx(10.123) and st["hot"][2]["grid"] == "off"


def test_edit_keeps_name_and_colour_and_validates(hc):
    db, _, _, cues = hc
    with db.session() as c:
        cues.set_cue(c, 1, 3, 4.0, name="  Drop  ", color="red")
        st = cues.set_cue(c, 1, 3, 8.0)                                  # move only
        d = st["hot"][0]
        assert d["name"] == "Drop" and d["color"] == "#e62828" and d["grid"] == "ours"
        st = cues.set_cue(c, 1, 3, d["start"], color="blue", snap_mode="off")   # recolour in place
        assert st["hot"][0]["grid"] == "ours" and st["hot"][0]["color"] == "#305aff"
        st = cues.set_cue(c, 1, 3, 8.0, name="")                         # clear the name
        assert st["hot"][0]["name"] is None
        for bad in (dict(num=8, start=1.0), dict(num=0, start=1.0, color="mauve"), dict(num=0, start=1.0, snap_mode="x")):
            num = bad.pop("num")
            with pytest.raises(ValueError):
                cues.set_cue(c, 1, num, **bad)
        assert len(cues.delete_cue(c, 1, 3)["hot"]) == 0
        with pytest.raises(ValueError):
            cues.state(c, 9999)


def test_rekordbox_grid_wins_and_copy_from_rekordbox(hc, tmp_path):
    db, _, rb, cues = hc
    x = _rb_xml(tmp_path, db, shift_ms=-25.0)       # Rekordbox's beats sit 25 ms before ours
    with db.session() as c:
        rb.import_from(c, "xml", str(x))
        g = cues.grid(c, 1)
        assert g["source"] == "rekordbox"
        st = cues.set_cue(c, 1, 0, 0.30 + 8 * PERIOD)                    # exactly on our beat 9
        assert st["hot"][0]["start"] == pytest.approx(0.30 + 8 * PERIOD - 0.025, abs=0.002)
        assert st["hot"][0]["grid"] == "rekordbox"
        assert st["in_rekordbox"] and any(q["kind"] == "hot" for q in st["rekordbox"])
        # the XML has a hot cue A at 1.000 s; pad A is taken, so nothing is copied unless replacing
        assert cues.from_rekordbox(c, 1)["copied"] == 0
        out = cues.from_rekordbox(c, 1, replace=True)
        assert out["copied"] == 1 and out["hot"][0]["start"] == pytest.approx(1.0) and out["hot"][0]["color"] == "#28e214"


def test_hot_cues_in_rekordbox_xml(hc, tmp_path):
    db, ex, rb, cues = hc
    with db.session() as c:
        cues.set_cue(c, 2, 0, 3.0, name="Intro", color="blue", snap_mode="off")
        cues.set_cue(c, 2, 4, 20.0, snap_mode="off")
        r = ex.export_xml(c, ["set:1"], str(tmp_path / "n.xml"))
        assert r["hot_cues"] == 2
        back = rb.read_xml(tmp_path / "n.xml")
        hot = sorted((q for q in back["tracks"]["2"]["cues"] if q["kind"] == "hot"), key=lambda q: q["num"])
        assert [(q["num"], round(q["start"], 3), q["name"], q["color"]) for q in hot] == \
            [(0, 3.0, "Intro", "#305aff"), (4, 20.0, None, "#28e214")]
        r = ex.export_xml(c, ["set:1"], str(tmp_path / "m.xml"), hot_cues=False)
        assert r["hot_cues"] == 0


def test_cues_go_with_the_track(hc):
    db, _, _, cues = hc
    with db.session() as c:
        cues.set_cue(c, 4, 0, 2.0)
        c.execute("DELETE FROM tracks WHERE id=4")
        assert c.execute("SELECT COUNT(*) FROM hot_cues WHERE track_id=4").fetchone()[0] == 0


def test_variable_rekordbox_grid_uses_its_own_beats(hc, tmp_path):
    db, _, rb, cues = hc
    x = _rb_xml(tmp_path, db, shift_ms=0.0)
    with db.session() as c:
        rb.import_from(c, "xml", str(x))
        rid = c.execute("SELECT rb_id FROM rb_tracks WHERE track_id=1").fetchone()[0]
        assert c.execute("SELECT COUNT(*) FROM rb_grids WHERE rb_id=?", (rid,)).fetchone()[0] == 1
        # a grid whose tempo changes halfway: beats every 0.5 s, then every 0.45 s from 20 s
        t = np.concatenate([np.arange(0.2, 20.0, 0.5), 20.2 + np.arange(0, 60) * 0.45])
        bb = ((np.arange(t.size)) % 4 + 1).astype("u1")
        c.execute("UPDATE rb_tracks SET grid_variable=1 WHERE rb_id=?", (rid,))
        c.execute("UPDATE rb_grids SET times=?, beats=? WHERE rb_id=?", (t.astype("<f8").tobytes(), bb.tobytes(), rid))
        g = cues.grid(c, 1)
        assert g["source"] == "rekordbox" and g["down"][0] and not g["down"][1]
        st = cues.set_cue(c, 1, 0, 20.2 + 10 * 0.45 + 0.1)
        assert st["hot"][0]["start"] == pytest.approx(20.2 + 10 * 0.45, abs=1e-6)
