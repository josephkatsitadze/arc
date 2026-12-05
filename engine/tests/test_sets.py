"""Phase 5: set briefs, target curves, slots, recommendations and peak/valley analysis.

A synthetic library with known values (no audio), so the expected outcome of every rule is known.
"""
from __future__ import annotations

import importlib
import json

import numpy as np
import pytest


@pytest.fixture()
def lib(tmp_path, monkeypatch):
    monkeypatch.setenv("DJINT_HOME", str(tmp_path / "home"))
    from djint import architect, config, db, explorer, mood, sets
    for m in (config, db, mood, explorer, sets, architect):
        importlib.reload(m)
    config.ensure_dirs()
    db.migrate()
    rng = np.random.default_rng(3)
    dark_dir = rng.standard_normal(1280)
    bright_dir = rng.standard_normal(1280)
    # 30 tracks: 0-19 dark instrumental techno (energy 3..9.5), 20-29 bright vocal house (energy 4..9)
    with db.session() as c:
        for i in range(30):
            dark = i < 20
            e = 3 + 6.5 * (i / 19) if dark else 4 + 5 * ((i - 20) / 9)
            c.execute("INSERT INTO tracks(id, path, title, artist, duration) VALUES (?,?,?,?,?)",
                      (i + 1, f"/m/{i}.flac", f"T{i}", "Dark Act" if dark else "Bright Act", 400))
            c.execute("""INSERT INTO track_analysis(track_id, analysis_version, bpm, key, key_strength, centroid_hz,
                         low_share, kick_coverage, swing, syncopation, offbeat, pulse_clarity, perc_ratio, onset_rate, bass_fill)
                         VALUES (?, 'test', ?, ?, 0.6, ?, 0.5, ?, 0.26, 0.3, 0.8, 0.6, ?, 4.0, 0.6)""",
                      (i + 1, 128.0 + (i % 5) * 0.5 if dark else 123.0, "8A" if dark else "11B",
                       900 if dark else 2600, 0.95 if dark else 0.8, 0.3 + 0.01 * i))
            c.execute("INSERT INTO track_dna(track_id, model_version, energy, drive, energy_range) VALUES (?, 'test', ?, ?, ?)",
                      (i + 1, round(e, 2), round(min(10, e + 0.5), 2), 4.5 if i % 4 == 0 else 1.5))
            # segments: every track has a 16-bar intro and outro; every third dark track a long breakdown
            segs = [("intro", 16, 0), ("groove", 32, 1), ("breakdown", 32 if i % 3 == 0 else 8, 0.1), ("drop", 32, 1), ("outro", 16, 0.5)]
            bar = 0
            for k, (lab, bars, kick) in enumerate(segs):
                c.execute("INSERT INTO track_segments VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                          (i + 1, k, bar * 1.9, (bar + bars) * 1.9, bar, bars, lab, e, e, kick))
                bar += bars
            mt = {"dark": 0.7 if dark else 0.02, "happy": 0.0 if dark else 0.6, "uplifting": 0.0 if dark else 0.6,
                  "meditative": 0.4 if dark else 0.0}
            c.execute("""INSERT INTO track_ml(track_id, ml_version, voice_mean, voice_fraction, voice_longest_s,
                         aggressive, sad, happy, relaxed, party, dark_timbre, dark_nsynth, danceability,
                         approachability, engagement, valence, arousal, moodtheme_json, styles_json)
                         VALUES (?, 'test', ?, ?, ?, ?, 0.1, ?, 0.3, ?, ?, ?, 0.99, ?, 0.7, ?, 6, ?, ?)""",
                      (i + 1, 0.02 if dark else 0.6, 0.01 if dark else 0.6, 1.0 if dark else 90.0,
                       0.5 if dark else 0.05, 0.05 if dark else 0.7, 0.3 if dark else 0.9,
                       0.8 if dark else 0.2, 0.7 if dark else 0.2, 0.1 if dark else 0.7, 3.5 if dark else 7.0,
                       json.dumps(mt), json.dumps([["Electronic---Techno", 0.8]] if dark else [["Electronic---House", 0.8]])))
            emb = (dark_dir if dark else bright_dir) + 0.6 * rng.standard_normal(1280)
            if i == 5:
                twin = emb
            if i == 6:  # track 7 is another copy of track 6
                emb = twin
            np.savez(config.FEATURE_DIR / f"{i + 1}.ml.npz", emb_mean=emb.astype(np.float32),
                     voice=np.zeros(10, np.float16), patch_hop_s=np.float32(1.0))
        c.execute("UPDATE tracks SET title='T5', artist='Dark Act' WHERE id=7")  # same name too
        mood.rescore(c)
    return db, sets, architect


def test_presets_and_generated_curves(lib):
    db, sets, _ = lib
    for pid, p in sets.PRESETS.items():
        b = sets.validate_brief(p["brief"])
        c = sets.generated_curves(b)
        e = [v for _, v in c["energy"]]
        if any(st["kind"] == "peak" for st in b["stages"]):
            assert max(e) == pytest.approx(b["peak_intensity"], abs=0.01), pid
        assert max(e) <= b["peak_intensity"] + 0.01
        assert all(1 <= v <= 10 for v in e)
        if b["stages"][0]["kind"] == "intro":
            assert e[0] == b["energy_start"]
        if b["stages"][-1]["kind"] in ("resolution", "build", "plateau"):
            assert e[-1] == b["energy_end"]
        assert c["bpm"] == [[0.0, b["bpm_start"]], [1.0, b["bpm_end"]]]
    # a two-peak journey: the release sits clearly below both peaks, the main peak is the higher one
    b = sets.validate_brief({**sets.PRESETS["deep_emotional"]["brief"]})
    spans = sets.stage_spans(b)
    c = sets.generated_curves(b)
    mid = lambda sp: sets.at(c["energy"], (sp["t0"] + sp["t1"]) / 2)  # noqa: E731
    peaks = [sp for sp in spans if sp["kind"] == "peak"]
    rel = next(sp for sp in spans if sp["kind"] == "release")
    assert len(peaks) == 2 and mid(peaks[1]) > mid(peaks[0]) > mid(rel) + 1.5
    # more breakdowns make the release deeper
    deeper = sets.generated_curves({**b, "breakdowns": "many"})
    assert sets.at(deeper["energy"], (rel["t0"] + rel["t1"]) / 2) < mid(rel)


@pytest.mark.parametrize("bad", [{"duration_min": 5}, {"target_tracks": 1}, {"bpm_range": [140, 120]},
                                 {"peak_intensity": 12}, {"vocals": "lots"}, {"atmosphere": ["spiciness"]},
                                 {"stages": [{"kind": "party"}]}])
def test_brief_validation(lib, bad):
    _, sets, _ = lib
    with pytest.raises(ValueError):
        sets.validate_brief({**sets.PRESETS["warm_up"]["brief"], **bad})


def test_slots_curves_and_brief_updates(lib):
    db, sets, _ = lib
    with db.session() as c:
        sid = sets.create(c, "Warm", "warm_up")
        s = sets.load(c, sid)
        assert len(s["slots"]) == 16 and all(x["track_id"] is None for x in s["slots"])
        with pytest.raises(ValueError):
            sets.set_slots(c, sid, [1, 1])
        sets.set_slots(c, sid, [None] * 9 + [3] + [None] * 6)
        sets.update(c, sid, brief={**s["brief"], "target_tracks": 6})  # cannot drop the placed track at slot 9
        assert len(sets.load(c, sid)["slots"]) == 10
        sets.update(c, sid, curves={"energy": [[0, 2], [0.5, 9], [1, 3]]})
        s = sets.load(c, sid)
        assert s["custom"] == ["energy"] and sets.at(s["curves"]["energy"], 0.5) == 9
        sets.update(c, sid, curves={"energy": [[0, 2], [0.5, 9], [0.5, 3], [1, 3]]})  # a step down stays a step down
        assert sets.load(c, sid)["curves"]["energy"][1:3] == [[0.5, 9], [0.5, 3]]
        sets.update(c, sid, reset_curves=["energy"])
        assert sets.load(c, sid)["custom"] == []
        with pytest.raises(ValueError):
            sets.update(c, sid, curves={"energy": [[0, 5]]})


def test_recommendations_follow_the_brief_and_explain(lib):
    db, sets, arch = lib
    with db.session() as c:
        sid = sets.create(c, "Dark", "dark_hypnotic")
        s = sets.load(c, sid)
        r = arch.recommend(c, s, 0, 8)
        ids = [x["track"]["id"] for x in r["candidates"]]
        assert ids and all(i <= 20 for i in ids[:5]), ids  # dark instrumental techno first
        assert not any(x["track"]["vocal_class"] == "full vocals" for x in r["candidates"])  # instrumental-only brief
        top = r["candidates"][0]
        assert top["reasons"] and top["summary"].startswith(("Strong", "Good", "Possible"))
        assert set(top["criteria"]) <= set(arch.WEIGHTS)
        # the target energy at the start is low: low-energy tracks score better on energy than loud ones
        e_scores = {x["track"]["id"]: x["criteria"].get("energy") for x in r["candidates"]}
        assert all(v is None or v >= 0 for v in e_scores.values())
        # place two tracks; the next slot is judged against its neighbour and never repeats a placed track
        sets.set_slots(c, sid, [1, 6] + [None] * (len(s["slots"]) - 2))
        s = sets.load(c, sid)
        r = arch.recommend(c, s, 2, 15)
        ids = [x["track"]["id"] for x in r["candidates"]]
        assert 1 not in ids and 6 not in ids and 7 not in ids  # 7 is a copy of 6
        assert any("harmony" in x["criteria"] for x in r["candidates"])
        assert len({d["track"]["id"] for d in r["directions"]}) == len(r["directions"])
        assert r["neighbours"]["previous"]["id"] == 6


def test_peak_and_valley_analysis(lib):
    db, sets, arch = lib
    with db.session() as c:
        sid = sets.create(c, "Test", "deep_emotional")
        s = sets.load(c, sid)
        sets.update(c, sid, brief={**s["brief"], "target_tracks": 12})

        rev = iter(range(1, 100))

        def place(energies):
            ids = list(range(1, len(energies) + 1))
            stamp = f"2030-01-01 00:00:{next(rev):02d}"  # as re-scoring does, so the index sees the change
            for t, e in zip(ids, energies):
                c.execute("UPDATE track_dna SET energy=?, computed_at=? WHERE track_id=?", (e, stamp, t))
            sets.set_slots(c, sid, ids)
            return arch.analyse(c, sets.load(c, sid))

        # early peak, then a long high plateau
        a = place([4, 9.5, 9.1, 8.8, 8.5, 8.4, 8.2, 8.6, 8.9, 8.3, 8.1, 8.0])
        titles = [f["title"] for f in a["findings"]]
        assert "The main peak arrives early" in titles
        assert "Energy stays high for too long" in titles
        # a well-shaped journey: valley before the main peak, peak where the brief wants it
        a = place([3.3, 4.4, 5.4, 6.5, 7.6, 4.0, 5.0, 7.1, 8.5, 9.5, 6.0, 3.6])
        titles = [f["title"] for f in a["findings"]]
        assert "A valley that builds anticipation" in titles
        assert "The main peak arrives early" not in titles and "Energy stays high for too long" not in titles
        assert a["main_peak"] == 9 and 5 in a["valleys"]
        assert any(st["kind"] == "build" for st in a["stages"])


def test_unfinished_set_is_judged_so_far(lib):
    db, sets, arch = lib
    with db.session() as c:
        sid = sets.create(c, "Half", "deep_emotional")
        s = sets.load(c, sid)
        sets.update(c, sid, brief={**s["brief"], "target_tracks": 20})
        for t, e in zip(range(1, 9), [4.0, 5.0, 6.0, 7.0, 6.5, 5.5, 4.5, 3.0]):
            c.execute("UPDATE track_dna SET energy=?, computed_at='2031-01-01 00:00:00' WHERE track_id=?", (e, t))
        # 8 of 20 placed, ending on a dip from a contrasting track: no ending has been placed yet
        sets.set_slots(c, sid, list(range(1, 9)) + [None] * 12)
        a = arch.analyse(c, sets.load(c, sid))
        titles = [f["title"] for f in a["findings"]]
        assert "Judged so far" in titles
        assert "The closing section feels disconnected" not in titles and "An abrupt ending" not in titles
        assert "The main peak arrives early" not in titles  # the brief's main peak is still ahead
