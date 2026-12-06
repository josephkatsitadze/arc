"""Exporting to tracks already in Rekordbox: their own cues, loops and grid travel in the XML, so
Rekordbox's "Import To Collection" adds ARC's cues without losing yours; automatic cues stay off
the pads you use in Rekordbox."""
from __future__ import annotations

import numpy as np
import pytest

from test_auto_cues import ac, bar  # noqa: F401
from test_cues import hc  # noqa: F401
from test_export import _rb_xml, mods  # noqa: F401
from test_transitions import lib  # noqa: F401


def _pads(track: dict) -> dict[int, dict]:
    return {q["num"]: q for q in track["cues"] if q["num"] is not None}


def test_export_keeps_rekordbox_cues_loops_and_grid(hc, tmp_path):  # noqa: F811
    db, ex, rb, cues = hc
    with db.session() as c:
        rb.import_from(c, "xml", str(_rb_xml(tmp_path, db, shift_ms=0.0)))
        # Rekordbox has pad A at 1.000 s and a memory cue "drop" at 12 s on tracks 1 and 2
        cues.set_cue(c, 1, 1, 6.0, name="mine")                                   # your ARC cue on pad B
        c.execute("INSERT INTO hot_cues(track_id, num, start, name, color, grid, auto) VALUES (2,0,30.0,'Drop','#e62828','ours',1)")
        grid_in = rb.read_xml(tmp_path / "rekordbox.xml")["tracks"]
        r = ex.export_xml(c, ["set:1"], str(tmp_path / "out.xml"))
    back = rb.read_xml(tmp_path / "out.xml")["tracks"]
    t1, t2 = _pads(back["1"]), _pads(back["2"])
    assert t1[0]["start"] == pytest.approx(1.0) and t1[1]["name"] == "mine"            # Rekordbox's pad A kept, yours added
    assert t2[0]["start"] == pytest.approx(1.0)                                         # an automatic cue never takes it
    assert any(q["name"] == "drop" and q["num"] is None for q in back["1"]["cues"])    # memory cue kept
    assert r["rekordbox_kept"] == {"tracks": 2, "hot": 2, "memory": 2, "grids": 2} and not r["replaced_pads"]
    assert r["not_in_rekordbox_import"] == [4]
    assert any("Import To Collection" in n for n in r["notes"])
    assert any("aren't in ARC's Rekordbox import" in n for n in r["notes"])
    # Rekordbox's grid comes back as it was (one TEMPO for a constant tempo)
    src = next(t for t in grid_in.values() if t.get("path", "").endswith(back["1"]["path"].split("/")[-1]))
    assert (tmp_path / "out.xml").read_text().count("<TEMPO") == 2
    assert back["1"]["grid_bpm"] == pytest.approx(src["grid_bpm"], abs=0.01)
    assert back["1"]["grid_downbeat"] == pytest.approx(src["grid_downbeat"], abs=0.002)


def test_your_arc_cue_on_a_rekordbox_pad_is_reported(hc, tmp_path):  # noqa: F811
    db, ex, rb, cues = hc
    with db.session() as c:
        rb.import_from(c, "xml", str(_rb_xml(tmp_path, db, shift_ms=0.0)))
        cues.set_cue(c, 1, 0, 8.0, name="new A")                                   # you chose a different pad A in ARC
        r = ex.export_xml(c, ["set:1"], str(tmp_path / "out.xml"))
    assert len(r["replaced_pads"]) == 1 and r["replaced_pads"][0].endswith("pad A")
    assert _pads(rb.read_xml(tmp_path / "out.xml")["tracks"]["1"])[0]["name"] == "new A"


def test_without_a_rekordbox_import_the_export_warns(hc, tmp_path):  # noqa: F811
    db, ex, _, cues = hc
    with db.session() as c:
        cues.set_cue(c, 1, 0, 8.0)
        r = ex.export_xml(c, ["set:1"], str(tmp_path / "out.xml"))
    assert r["rekordbox_kept"]["tracks"] == 0
    assert any(n.startswith("ARC has no Rekordbox import") for n in r["notes"])


def test_automatic_cues_leave_rekordbox_pads_and_tracks_alone(ac, tmp_path):  # noqa: F811
    db, cues = ac
    from djint import rekordbox as rb
    with db.session() as c:
        rb.import_from(c, "xml", str(_rb_xml(tmp_path, db, shift_ms=0.0)))
        r = cues.auto_place(c, 1)
        assert r["placed"] > 0 and r["rekordbox_pads"] == [0]
        assert 0 not in {h["num"] for h in r["hot"]} and "Rekordbox" in r["warnings"][-1]
        c.execute("DELETE FROM hot_cues")
        b = cues.auto_bulk(c, [1, 2])                                              # both have cues in Rekordbox
        assert b["skipped_with_own_cues"] == 2 and b["cues"] == 0


def test_tempo_segments():
    from djint.export import tempo_segments
    t = 0.3 + np.arange(400) * 60 / 128
    seg = tempo_segments(t, (np.arange(400) % 4) + 1)
    assert len(seg) == 1 and seg[0]["Bpm"] == "128.00" and seg[0]["Inizio"] == "0.300" and seg[0]["Battito"] == "1"
    rng = np.random.default_rng(1)
    assert len(tempo_segments(t + rng.uniform(-0.0005, 0.0005, t.size), np.ones(400, int))) == 1   # ms rounding: one entry
    t2 = np.concatenate([t[:200], t[199] + np.arange(1, 201) * 60 / 130])                          # tempo change
    seg = tempo_segments(t2, (np.arange(400) % 4) + 1)
    assert [s["Bpm"] for s in seg] == ["128.00", "130.00"] and float(seg[1]["Inizio"]) == pytest.approx(t[199], abs=0.001)
