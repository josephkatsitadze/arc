"""Transition Lab mix mode: ranked suggestions out of one track, filters, your ratings, mix cues on hot cues."""
from __future__ import annotations

import importlib

import pytest

from test_transitions import lib  # noqa: F401  (fixture: tracks 1-5, see there)


def test_ranks_every_track_in_tempo_range_with_phrase_cues(lib):  # noqa: F811
    db, tr, _ = lib
    with db.session() as c:
        r = tr.next_tracks(c, 1)
        scores = [s["score"] for s in r["suggestions"]]
        assert r["considered"] == 4 and scores == sorted(scores, reverse=True)
        assert 1 not in {s["b"]["id"] for s in r["suggestions"]}
        by = {s["b"]["id"]: s for s in r["suggestions"]}
        e = tr.evaluate(c, 1, 2)
        assert by[2]["score"] == e["score"] and by[2]["plan"] == e["plan"]          # the same rules as the lab
        assert by[2]["cues"]["bars"] in (8, 16, 32) and by[2]["cues"]["a_out_bar"] % 4 == 1   # on the phrase grid
        assert by[2]["tempo_change"] == pytest.approx(-1.6, abs=0.1)
        assert any(f["id"] == "harmonic_clash" for f in by[3]["flags"])               # 8A -> 3B is shown, not hidden
        assert by[3]["harmony"] and "clash" in by[3]["harmony"]


def test_filters_tempo_energy_keys(lib):  # noqa: F811
    db, tr, _ = lib
    with db.session() as c:
        assert {s["b"]["id"] for s in tr.next_tracks(c, 1, max_tempo_change=1.0)["suggestions"]} == {3, 4, 5}   # 126 BPM is out
        r = tr.next_tracks(c, 1, compatible_keys=True)
        assert 3 not in {s["b"]["id"] for s in r["suggestions"]} and r["skipped"]["key"] == 1
        lift = tr.next_tracks(c, 1, direction="lift")                                  # A energy 6.0
        assert {s["b"]["id"] for s in lift["suggestions"]} == {2, 3}                  # +0.5, +0.4
        cool = tr.next_tracks(c, 2, direction="cool")                                  # A energy 6.5
        assert all(s["energy_change"] <= -0.3 for s in cool["suggestions"])
        with pytest.raises(ValueError, match="direction"):
            tr.next_tracks(c, 1, direction="sideways")


def test_your_low_rating_removes_a_suggestion_and_an_accepted_clash_passes_the_key_filter(lib):  # noqa: F811
    db, tr, _ = lib
    with db.session() as c:
        tr.save(c, 1, 2, rating=1)
        r = tr.next_tracks(c, 1)
        assert 2 not in {s["b"]["id"] for s in r["suggestions"]} and r["skipped"]["rated_low"] == 1
        assert 2 in {s["b"]["id"] for s in tr.next_tracks(c, 1, include_rated_low=True)["suggestions"]}
        tr.save(c, 1, 4, rating=5, note="lovely")
        four = next(s for s in tr.next_tracks(c, 1)["suggestions"] if s["b"]["id"] == 4)
        assert four["rating"] == 5 and four["note"] == "lovely"
        tr.save(c, 1, 3, accepted=["harmonic_clash"])                                  # you decided the clash is fine
        assert 3 in {s["b"]["id"] for s in tr.next_tracks(c, 1, compatible_keys=True)["suggestions"]}


def test_your_saved_mix_points_are_used(lib):  # noqa: F811
    db, tr, _ = lib
    with db.session() as c:
        tr.save(c, 1, 2, plan={"out_bar": 32, "in_bar": 0, "bars": 8})
        s = next(s for s in tr.next_tracks(c, 1)["suggestions"] if s["b"]["id"] == 2)
        assert s["plan"] == {"out_bar": 32, "in_bar": 0, "bars": 8} and s["custom_plan"] and s["cues"]["a_out_bar"] == 33


def test_save_mix_cues_on_hot_cues(lib):  # noqa: F811
    db, tr, _ = lib
    from djint import cues
    importlib.reload(cues)
    with db.session() as c:
        e = tr.evaluate(c, 1, 2)
        r = tr.save_mix_cues(c, 1, 2)
        a, b = r["placed"]
        assert a["pad"] == "A" and a["name"] == "Out → T2" and not a["existing"]
        assert b["pad"] == "A" and b["name"] == "In ← T1"
        ix = tr.explorer.index(c)
        assert a["start"] == pytest.approx(tr.bar_time(tr.deck(c, ix, 1), e["plan"]["out_bar"]), abs=0.002)
        assert cues.state(c, 1)["hot"][0]["auto"] == 0                                # yours, not automatic
        again = tr.save_mix_cues(c, 1, 2)                                              # already there: nothing added
        assert all(p["existing"] for p in again["placed"]) and len(cues.state(c, 1)["hot"]) == 1
        for n in range(8):
            cues.set_cue(c, 2, n, 5.0 + n * 3, snap_mode="off")
        n_before = len(cues.state(c, 3)["hot"])
        with pytest.raises(ValueError, match="pads"):
            tr.save_mix_cues(c, 3, 2)                                                  # B full: A is not touched either
        assert len(cues.state(c, 3)["hot"]) == n_before


def test_other_copies_of_the_same_song_are_not_suggested(lib):  # noqa: F811
    db, tr, _ = lib
    with db.session() as c:
        c.execute("UPDATE tracks SET title='T1 (Original Mix)' WHERE id=2")         # same artist, same title
        c.execute("UPDATE tracks SET title='T1' WHERE id=1")
        r = tr.next_tracks(c, 1)
        assert 2 not in {s["b"]["id"] for s in r["suggestions"]} and r["skipped"]["same_song"] == 1
