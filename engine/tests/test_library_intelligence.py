"""Phase 4: mood interpretation, vocal classes, Explorer filters & similarity, tags, crates, ratings.

These tests insert known model outputs and measurements directly (no audio), so the expected
result of every rule is known exactly.
"""
from __future__ import annotations

import importlib
import json

import numpy as np
import pytest


@pytest.fixture()
def lib(tmp_path, monkeypatch):
    monkeypatch.setenv("DJINT_HOME", str(tmp_path / "home"))
    from djint import config, db, dna, explorer, mood, userdata
    for m in (config, db, mood, dna, explorer, userdata):
        importlib.reload(m)
    config.ensure_dirs()
    db.migrate()
    rng = np.random.default_rng(1)
    base = rng.standard_normal(1280).astype(np.float32)
    # 12 tracks: 0-5 dark instrumental techno around 130 BPM, 6-11 bright vocal house around 122
    with db.session() as c:
        for i in range(12):
            dark = i < 6
            c.execute("INSERT INTO tracks(id, path, title, artist, duration, date_added) VALUES (?,?,?,?,?,?)",
                      (i + 1, f"/m/{i}.flac", f"Track {i}", "Techno Act" if dark else "House Act", 360 + i,
                       f"2024-0{1 + i % 9}-01"))
            c.execute("""INSERT INTO track_analysis(track_id, analysis_version, bpm, key, key_strength, centroid_hz,
                         low_share, kick_coverage, swing, syncopation, offbeat, pulse_clarity, perc_ratio, onset_rate, bass_fill)
                         VALUES (?, 'test', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                      (i + 1, (130.0 if i == 1 else 130.0 + i * 0.5) if dark else 122.0 + (i - 6) * 0.5, "8A" if dark else "11B",
                       0.4 if dark else 0.8, 900 + 50 * i if dark else 2500 + 50 * i, 0.5, 0.95 if dark else 0.8,
                       0.26 if dark else 0.33, 0.2, 0.3, 0.8, 0.6, 4.0, 0.6))
            c.execute("INSERT INTO track_dna(track_id, model_version, energy, drive, energy_range) VALUES (?, 'test', ?, ?, ?)",
                      (i + 1, 7.0 + (i % 3) * 0.5, 8.0 if dark else 5.0, 2.0 if dark else 5.0))
            mt = {"dark": 0.6 - 0.05 * i if dark else 0.02, "deep": 0.5, "happy": 0.0 if dark else 0.4,
                  "uplifting": 0.0 if dark else 0.5, "melancholic": 0.1, "meditative": 0.3 if dark else 0.0}
            c.execute("""INSERT INTO track_ml(track_id, ml_version, voice_mean, voice_fraction, voice_longest_s,
                         aggressive, sad, happy, relaxed, party, dark_timbre, dark_nsynth, danceability,
                         approachability, engagement, valence, arousal, moodtheme_json, styles_json)
                         VALUES (?, 'test', ?, ?, ?, ?, 0.1, ?, 0.3, 0.8, ?, ?, 0.99, ?, 0.8, ?, 6, ?, ?)""",
                      (i + 1, 0.02 if dark else 0.5, 0.01 if dark else (0.2 if i == 6 else 0.6),
                       1.0 if dark else (12.0 if i == 6 else 90.0), 0.4 if dark else 0.05,
                       0.05 if dark else 0.5, 0.8 - 0.02 * i if dark else 0.3, 0.7 if dark else 0.2,
                       0.1 if dark else 0.6, 4.0 if dark else 6.5, json.dumps(mt),
                       json.dumps([["Electronic---Techno", 0.7], ["Electronic---Dub Techno", 0.2]] if dark else
                                  [["Electronic---Deep House", 0.6], ["Electronic---House", 0.3]])))
            emb = base + (2.0 if dark else -2.0) * np.sin(np.arange(1280) * 0.01) + 0.3 * rng.standard_normal(1280)
            if i == 1:
                emb = None  # track 2 gets the same audio as track 1 below
            if i == 0:
                twin = emb
            voice = np.zeros(400)
            if i == 6:  # short samples: eight 10 s stretches -> 20 %, longest 10 s
                for k in range(8):
                    voice[k * 50: k * 50 + 10] = 1
            elif not dark:  # a sung track: 60 % in one long stretch
                voice[:240] = 1
            np.savez(config.FEATURE_DIR / f"{i + 1}.ml.npz", emb_mean=(twin if emb is None else emb).astype(np.float32),
                     voice=voice.astype(np.float16), patch_hop_s=np.float32(1.0))
        mood.rescore(c)
    return config, db, explorer, mood, userdata, dna


def test_mood_axes_rank_by_their_inputs(lib):
    config, db, explorer, mood, *_ = lib
    with db.session() as c:
        m = {r["track_id"]: json.loads(r["mood_json"]) for r in c.execute("SELECT track_id, mood_json FROM track_dna")}
    dark = np.mean([m[i]["darkness"]["value"] for i in range(1, 7)])
    bright = np.mean([m[i]["darkness"]["value"] for i in range(7, 13)])
    assert dark > 7 and bright < 4, (dark, bright)
    assert np.mean([m[i]["euphoria"]["value"] for i in range(7, 13)]) > np.mean([m[i]["euphoria"]["value"] for i in range(1, 7)])
    ax = m[1]["darkness"]
    assert 1 <= ax["value"] <= 10 and 0 < ax["confidence"] <= mood.MODEL_CAP
    assert {i["input"] for i in ax["inputs"]} >= {"dark timbre (model)", "valence (DEAM)"}
    assert len(m[1]) == 13


@pytest.mark.parametrize("frac,longest,cls", [(0.01, 1, "instrumental"), (0.2, 12, "vocal samples"),
                                              (0.6, 90, "full vocals"), (0.5, 10, "vocal samples"), (0.3, 16, "full vocals"),
                                              (0.05, 9, "vocal samples"), (None, None, None)])
def test_vocal_classes(lib, frac, longest, cls):
    assert lib[3].vocal_class(frac, longest)[0] == cls


def test_explorer_combined_filters_and_sorts(lib):
    config, db, explorer, *_ = lib
    with db.session() as c:
        r = explorer.query(c, {"bpm": [124, 134], "moods": {"darkness": [5.5, 10]}, "vocal": ["instrumental"],
                               "drive": [7, 10], "sort": "bpm"})
        assert [t["id"] for t in r["tracks"]] == [1, 2, 3, 4, 5, 6]
        r = explorer.query(c, {"vocal": ["full vocals", "vocal samples"], "styles": ["Deep House"]})
        assert {t["id"] for t in r["tracks"]} == set(range(7, 13))
        assert next(t for t in r["tracks"] if t["id"] == 7)["vocal_class"] == "vocal samples"
        r = explorer.query(c, {"bpm": [64.5, 66], "bpm_halfdouble": True})
        assert {t["id"] for t in r["tracks"]} == {1, 2, 3, 4, 5}  # 130-132 BPM at half time
        r = explorer.query(c, {"key_compatible": "9A"})  # 8A is a fifth from 9A; 11B is not related
        assert {t["id"] for t in r["tracks"]} == set(range(1, 7))
        r = explorer.query(c, {"sort": "date_added", "desc": True, "limit": 3})
        assert len(r["tracks"]) == 3 and r["total"] == 12


def test_similarity_is_explained_and_not_bpm_only(lib):
    config, db, explorer, *_ = lib
    with db.session() as c:
        r = explorer.query(c, {"similar_to": 1, "limit": 12})
        ids = [t["id"] for t in r["tracks"]]
        assert 1 not in ids and ids[0] == 2  # identical audio embedding ranks first
        assert set(ids[:5]) == {2, 3, 4, 5, 6}  # the rest of the dark techno before any house
        top = r["tracks"][0]
        assert top["why"] and "sound" in top["aspects"] and "mood" in top["aspects"]
        # sound-only similarity still works when BPM/key are switched off
        r2 = explorer.query(c, {"similar_to": 7, "weights": {"tempo": 0, "harmony": 0, "energy": 0, "mood": 0, "groove": 0, "sound": 1}})
        assert {t["id"] for t in r2["tracks"][:5]} <= set(range(8, 13))


def test_near_duplicates_find_same_audio(lib):
    config, db, explorer, *_ = lib
    with db.session() as c:
        d = explorer.near_duplicates(c)
    same = [g for g in d["groups"] if g["kind"] == "same audio"]
    assert any({t["id"] for t in g["tracks"]} == {1, 2} for g in same)


def test_tags_crates_ratings_and_overlooked(lib):
    config, db, explorer, mood, userdata, dna = lib
    with db.session() as c:
        t = userdata.create_tag(c, "Warm-up")
        with pytest.raises(ValueError):
            userdata.create_tag(c, "warm-up")  # case-insensitive unique
        userdata.tag_tracks(c, t["id"], [7, 8])
        assert {x["id"] for x in explorer.query(c, {"tags_all": [t["id"]]})["tracks"]} == {7, 8}
        assert {x["id"] for x in explorer.query(c, {"tags_none": [t["id"]]})["tracks"]} == set(range(1, 13)) - {7, 8}
        cr = userdata.create_crate(c, "Peak", "manual")
        userdata.crate_tracks(c, cr["id"], [3])
        smart = userdata.create_crate(c, "Dark ones", "smart", {"moods": {"darkness": [7, 10]}})
        with pytest.raises(ValueError):
            userdata.crate_tracks(c, smart["id"], [1])
        userdata.set_rating(c, 1, 5)
        with pytest.raises(ValueError):
            userdata.set_rating(c, 1, 9)
        userdata.mark_opened(c, 4)
        o = explorer.overlooked(c)
        like = next(g for g in o["groups"] if g["id"] == "like_favourites")
        ids = [x["id"] for x in like["tracks"]]
        assert 1 not in ids and 3 not in ids and 4 not in ids and 7 not in ids  # touched tracks are excluded
        assert ids[0] == 2  # sounds like track 1, which is rated 5
        # manual corrections win over model output
        dna.set_override(c, 9, "vocal", "instrumental")
        dna.set_override(c, 9, "mood:darkness", "9")
        with pytest.raises(ValueError):
            dna.set_override(c, 9, "mood:nonsense", "5")
        with pytest.raises(ValueError):
            dna.set_override(c, 9, "vocal", "lots")
    with db.session() as c:
        r = explorer.query(c, {"vocal": ["instrumental"], "moods": {"darkness": [8.5, 10]}})
        assert 9 in {x["id"] for x in r["tracks"]}
