"""Automatic hot cues from the structure analysis: placement, priorities, never touching your own cues."""
from __future__ import annotations

import numpy as np
import pytest

from test_cues import PERIOD, hc  # noqa: F401  (fixture)
from test_export import _rb_xml, mods  # noqa: F401
from test_transitions import lib  # noqa: F401

BAR = 4 * PERIOD
T0 = 0.30                      # track 1's first downbeat


def bar(n: int) -> float:
    return T0 + n * BAR


@pytest.fixture()
def ac(hc, monkeypatch):  # noqa: F811
    """Track 1 with a known structure: intro 8, breakdown 8, build 8, drop 8, outro 8 bars;
    the kick enters at bar 4 and the mix-out point is at bar 32 (where the outro starts).
    The test audio does not follow this made-up structure, so the audio refinement is off here
    (it has its own test below)."""
    db, _, _, cues = hc
    monkeypatch.setattr(cues, "REFINE", False)
    with db.session() as c:
        c.execute("DELETE FROM track_segments WHERE track_id=1")
        c.execute("DELETE FROM track_cues WHERE track_id=1")
        for i, (lab, b0, e, k) in enumerate([("intro", 0, 3.0, 0.5), ("breakdown", 8, 2.0, 0.1), ("build", 16, 4.0, 0.5),
                                              ("drop", 24, 8.0, 1.0), ("outro", 32, 3.0, 0.8)]):
            c.execute("INSERT INTO track_segments(track_id, idx, start, end, start_bar, bars, label, energy, drive, kick) "
                      "VALUES (1,?,?,?,?,8,?,?,5,?)", (i, bar(b0), bar(b0 + 8), b0, lab, e, k))
        c.executemany("INSERT INTO track_cues(track_id, kind, time, bar, note) VALUES (1,?,?,?,?)",
                      [("mix_in", bar(0), 0, "Beatless intro, 4 bars"), ("mix_in", bar(4), 4, "Kick enters at bar 5"),
                       ("mix_out", bar(32), 32, "16 bars before the kick ends")])
        c.execute("UPDATE track_analysis SET downbeat_confidence=0.2 WHERE track_id=1")
    return db, cues


def test_places_cues_in_track_order_with_names_colours_and_reasons(ac):
    db, cues = ac
    with db.session() as c:
        st = cues.auto_place(c, 1)
    hot = st["hot"]
    assert [h["name"] for h in hot] == ["Intro", "Kick in", "Breakdown", "Build-up", "Drop", "Mix out"]
    assert [h["pad"] for h in hot] == list("ABCDEF")                       # left to right through the track
    assert [h["start"] for h in hot] == sorted(h["start"] for h in hot)
    for h, b in zip(hot, [0, 4, 8, 16, 24, 32]):
        assert h["start"] == pytest.approx(bar(b), abs=0.002)               # on the beat grid
        assert h["auto"] == 1 and h["note"]
    assert hot[4]["color"] == cues.COLORS["red"] and hot[2]["color"] == cues.COLORS["blue"]
    assert "build" in hot[4]["note"] and "4.0 → 8.0" in hot[4]["note"]   # the reason shows its inputs
    # the outro starts on the same bar as the mix-out point: one cue, the more useful one
    assert "Outro" not in [h["name"] for h in hot] and st["placed"] == 6 and st["warnings"] == []


def test_your_cues_are_never_moved_and_take_their_pads(ac):
    db, cues = ac
    with db.session() as c:
        cues.set_cue(c, 1, 0, bar(24), name="my drop")                    # pad A, at the drop
        cues.set_cue(c, 1, 7, bar(2))                                       # pad H
        st = cues.auto_place(c, 1)
    by = {h["pad"]: h for h in st["hot"]}
    assert by["A"]["name"] == "my drop" and by["A"]["auto"] == 0
    assert by["H"]["auto"] == 0 and by["H"]["start"] == pytest.approx(bar(2), abs=0.002)
    names = [h["name"] for h in st["hot"] if h["auto"]]
    assert "Drop" not in names                                              # you already have a cue there
    assert [h["pad"] for h in st["hot"] if h["auto"]] == list("BCDEF")


def test_only_as_many_cues_as_free_pads_most_important_first(ac):
    db, cues = ac
    with db.session() as c:
        for n in range(5):                                                  # pads A-E taken, 3 left
            cues.set_cue(c, 1, n, 60 + n * 2.0, snap_mode="off")
        st = cues.auto_place(c, 1)
    assert sorted(h["name"] for h in st["hot"] if h["auto"]) == ["Breakdown", "Drop", "Intro"]
    assert st["skipped"] == 3


def test_redo_replaces_only_automatic_cues_and_an_edited_cue_becomes_yours(ac):
    db, cues = ac
    with db.session() as c:
        st = cues.auto_place(c, 1)
        drop = next(h for h in st["hot"] if h["name"] == "Drop")
        cues.set_cue(c, 1, drop["num"], drop["start"], name="DROP!", snap_mode="off")   # rename only
        c.execute("DELETE FROM track_segments WHERE track_id=1 AND label='breakdown'")   # the analysis changes
        st = cues.auto_place(c, 1, "redo")
    by = {h["name"]: h for h in st["hot"]}
    assert by["DROP!"]["auto"] == 0 and by["DROP!"]["note"]                # kept, still says why it was placed
    assert "Breakdown" not in by and "Drop" not in by
    with db.session() as c:
        again = cues.auto_place(c, 1, "fill")                              # nothing new to add
    assert again["placed"] == 0


def test_not_analysed_bad_mode_and_uncertain_downbeat(ac):
    db, cues = ac
    with db.session() as c:
        with pytest.raises(ValueError, match="not been analysed"):
            cues.auto_place(c, 999)
        with pytest.raises(ValueError, match="fill or redo"):
            cues.auto_place(c, 1, "all")
        c.execute("UPDATE track_analysis SET downbeat_confidence=0.01 WHERE track_id=1")
        assert "uncertain" in cues.auto_plan(c, 1)["warnings"][0]


def test_bulk_skips_tracks_with_your_cues(ac):
    db, cues = ac
    with db.session() as c:
        ids = [r[0] for r in c.execute("SELECT DISTINCT track_id FROM track_segments")]
        cues.set_cue(c, 1, 0, bar(1))
        r = cues.auto_bulk(c)
        assert r["skipped_with_own_cues"] == 1 and r["tracks"] == len(ids) - 1
        assert c.execute("SELECT COUNT(*) FROM hot_cues WHERE track_id=1 AND auto=1").fetchone()[0] == 0


def test_snapping_continues_the_grid_before_it_starts(hc):  # noqa: F811
    _, _, _, cues = hc
    beats = 13.486 + np.arange(100) * 0.48                                  # Rekordbox's grid starts at the first kick
    gr = {"beats": beats, "down": (np.arange(100) % 4) == 0}
    assert cues.snap(gr, 1.0, "beat") == pytest.approx(13.486 - 26 * 0.48)  # 1.006: not pulled to 13.486
    assert cues.snap(gr, 2.0, "bar") == pytest.approx(13.486 - 24 * 0.48)
    assert cues.snap(gr, 13.5, "beat") == pytest.approx(13.486)
    assert cues.snap(gr, beats[-1] + 4 * 0.48 + 0.1, "beat") == pytest.approx(beats[-1] + 4 * 0.48)


def test_xml_export_can_fill_tracks_without_cues(hc, tmp_path):  # noqa: F811
    db, ex, _, cues = hc
    with db.session() as c:
        cues.set_cue(c, 2, 0, 5.0, name="mine")                            # track 2 keeps only its own cue
        r = ex.export_xml(c, ["set:1"], str(tmp_path / "a.xml"), auto_cues=True)
        assert r["auto_cues"]["skipped_with_own_cues"] == 1 and r["auto_cues"]["cues"] > 0
        assert c.execute("SELECT COUNT(*) FROM hot_cues WHERE track_id=2 AND auto=1").fetchone()[0] == 0
        n_auto = c.execute("SELECT COUNT(*) FROM hot_cues WHERE auto=1 AND track_id IN (1,4)").fetchone()[0]
    xml = (tmp_path / "a.xml").read_text()
    assert 'Name="mine"' in xml and xml.count("<POSITION_MARK") >= n_auto + 1
    with db.session() as c:                                                # off by default
        before = c.execute("SELECT COUNT(*) FROM hot_cues").fetchone()[0]
        cues_ = ex.export_xml(c, ["set:1"], str(tmp_path / "b.xml"))
        assert "auto_cues" not in cues_ and c.execute("SELECT COUNT(*) FROM hot_cues").fetchone()[0] == before


def test_audio_edge_finds_where_the_low_end_really_changes(hc):  # noqa: F811
    _, _, _, cues = hc
    fps, step = 100.0, 0.5                                                  # 120 BPM, bars of 2 s
    beats = np.arange(0, 120, step)
    gr = {"source": "rekordbox", "beats": beats, "down": (np.arange(beats.size) % 4) == 0}
    low = np.full(int(120 * fps), 30, np.uint8)
    low[int(40 * fps):int(70 * fps)] = 220                                  # bass in from 40 s, out at 70 s
    bars = {"wave": np.stack([low, low, low]), "wave_fps": fps}
    assert cues.audio_edge(bars, gr, 38.5, "drop") == pytest.approx(40.0)   # our bar line 3 beats early
    assert cues.audio_edge(bars, gr, 41.5, "drop") == pytest.approx(40.0)
    assert cues.audio_edge(bars, gr, 70.5, "breakdown") == pytest.approx(70.0)
    assert cues.audio_edge(None, gr, 40.0, "drop") is None                  # no waveform: left as it was
    ours = {**gr, "source": "ours"}
    assert cues.audio_edge(bars, ours, 39.4, "drop") == pytest.approx(40.0)  # our grid: any beat within a bar
