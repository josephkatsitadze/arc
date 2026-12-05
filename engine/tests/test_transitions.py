"""Phase 6: transition scoring, overrides and the rendered preview.

Synthetic tracks with known beat grids, keys, bass and vocals, so every expected outcome is known.
The preview test renders real audio through FFmpeg and checks, in the rendered file, that B's kicks
land on A's beat grid.
"""
from __future__ import annotations

import importlib
import json
import shutil

import numpy as np
import pytest

SR = 44100


def kick_track(bpm: float, first: float, bars: int, *, freq: float = 55.0, intro_bars: int = 0) -> np.ndarray:
    """Stereo audio with a short decaying sine kick on every beat (silent before `first`).
    Beats in the first `intro_bars` bars are quieter hats instead of kicks (a beatless-ish intro)."""
    period = 60.0 / bpm
    n = int((first + bars * 4 * period + 1.0) * SR)
    x = np.zeros(n, np.float32)
    t = np.arange(int(0.12 * SR)) / SR
    kick = (np.sin(2 * np.pi * freq * t) * np.exp(-t * 35)).astype(np.float32)
    hat = (np.random.default_rng(0).standard_normal(int(0.02 * SR)) * 0.05).astype(np.float32)
    for k in range(bars * 4):
        i = int(round((first + k * period) * SR))
        src = hat if k < intro_bars * 4 else kick
        x[i:i + len(src)] += src[: max(0, n - i)]
    return np.column_stack([x, x])


@pytest.fixture()
def lib(tmp_path, monkeypatch):
    monkeypatch.setenv("DJINT_HOME", str(tmp_path / "home"))
    from djint import architect, config, db, explorer, mood, preview, sets, transitions
    for m in (config, db, mood, explorer, sets, architect, transitions, preview):
        importlib.reload(m)
    config.ensure_dirs()
    db.migrate()
    import soundfile as sf
    rng = np.random.default_rng(5)
    base = rng.standard_normal(1280)
    # id: bpm, first beat, key, energy, intro bars (hats only), voice everywhere?, bass level
    spec = {
        1: (128.0, 0.30, "8A", 6.0, 0, False, 1.0),
        2: (126.0, 0.70, "8A", 6.5, 16, False, 1.0),   # compatible, 16-bar intro
        3: (128.0, 0.10, "3B", 6.4, 0, False, 1.0),    # key clash, full bass from bar 1
        4: (128.0, 0.25, "8A", 6.2, 16, True, 1.0),    # vocals throughout
        5: (128.0, 0.20, "9A", 6.1, 16, True, 1.0),    # vocals throughout
    }
    bars = 48
    with db.session() as c:
        for tid, (bpm, first, key, energy, intro, voc, bass) in spec.items():
            path = tmp_path / f"t{tid}.wav"
            sf.write(path, kick_track(bpm, first, bars, intro_bars=intro), SR, subtype="PCM_16")
            dur = first + bars * 240 / bpm + 1
            c.execute("INSERT INTO tracks(id, path, title, artist, duration) VALUES (?,?,?,?,?)",
                      (tid, str(path), f"T{tid}", "Act", dur))
            c.execute("""INSERT INTO track_analysis(track_id, analysis_version, bpm, bpm_confidence, key, key_confidence,
                         tempo_stable, downbeat_confidence, lufs, centroid_hz, perc_ratio, low_share, kick_coverage,
                         swing, syncopation, offbeat, pulse_clarity, onset_rate, bass_fill)
                         VALUES (?, 'test', ?, 0.9, ?, 0.8, 1, 0.8, -9.0, 1000, 0.5, 0.5, 0.9, 0.26, 0.3, 0.8, 0.6, 4.0, 0.6)""",
                      (tid, bpm, key))
            c.execute("INSERT INTO track_dna(track_id, model_version, energy, drive, energy_range) VALUES (?, 'test', ?, 6, 2)",
                      (tid, energy))
            period = 60 / bpm
            grid = first + period * np.arange(bars * 4)
            kick = np.array([0.0 if k < intro else 1.0 for k in range(bars)])
            low = np.array([0.1 if k < intro else 0.5 * bass for k in range(bars)])
            np.savez(config.FEATURE_DIR / f"{tid}.npz", grid=grid, bar_t=grid[::4], bar_kick=kick, bar_low_share=low,
                     bar_bass_fill=np.full(bars, 0.8), bar_onset_rate=np.where(kick > 0, 4.0, 1.0),
                     bar_loud=np.full(bars, -10.0), wave=np.zeros((3, 10), np.uint8), wave_fps=np.float32(10))
            segs = ([("intro", 0, intro)] if intro else []) + [("groove", intro, 24 - intro), ("drop", 24, 16), ("outro", 40, 8)]
            for k, (lab, s0, nb) in enumerate(segs):
                c.execute("INSERT INTO track_segments VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                          (tid, k, grid[s0 * 4], grid[min(len(grid) - 1, (s0 + nb) * 4 - 1)], s0, nb, lab, energy, 6, kick[s0]))
            c.execute("""INSERT INTO track_ml(track_id, ml_version, voice_mean, voice_fraction, voice_longest_s, moodtheme_json, styles_json)
                         VALUES (?, 'test', ?, ?, ?, '{}', '[["Electronic---Techno", 0.8]]')""",
                      (tid, 0.8 if voc else 0.0, 0.9 if voc else 0.0, 200 if voc else 0))
            np.savez(config.FEATURE_DIR / f"{tid}.ml.npz", emb_mean=(base + rng.standard_normal(1280)).astype(np.float32),
                     voice=np.full(int(dur), 0.9 if voc else 0.0, np.float16), patch_hop_s=np.float32(1.0))
        mood.rescore(c)
    return db, transitions, preview


def test_suggested_plan_sits_on_the_phrase(lib):
    db, tr, _ = lib
    with db.session() as c:
        e = tr.evaluate(c, 1, 2)
    p = e["plan"]
    assert p["out_bar"] % 4 == 0 and p["in_bar"] % 4 == 0
    assert p["bars"] == 16 and p["in_bar"] == 0          # B's 16-bar intro plays under A ...
    assert p["out_bar"] + p["bars"] == 48                  # ... while A plays its last 16 bars
    assert "phrase_mismatch" not in [f["id"] for f in e["flags"]]
    assert 1 <= e["score"] <= 100 and e["summary"].split(".")[0] in ("Strong transition", "Good transition")


def test_clash_flags_and_creative_override(lib):
    db, tr, _ = lib
    with db.session() as c:
        good = tr.evaluate(c, 1, 2)
        clash = tr.evaluate(c, 1, 3)
        ids = [f["id"] for f in clash["flags"]]
        assert "harmonic_clash" in ids and "conflicting_bass" in ids   # both basslines, clashing keys
        assert clash["score"] < good["score"]
        assert "keys clash" in clash["problems"]["harmony"]
        # mark the clash as intentional: harmony no longer counts against the score
        tr.save(c, 1, 3, accepted=["harmonic_clash"])
        ok = tr.evaluate(c, 1, 3)
        assert ok["score"] > clash["score"] and "harmony" in ok["excluded"]
        assert "Accepted as intentional: harmonic clash" in ok["summary"]
        assert next(f for f in ok["flags"] if f["id"] == "harmonic_clash")["accepted"]
        with pytest.raises(ValueError):
            tr.save(c, 1, 3, accepted=["made_up"])
        # a moved mix point is kept, and off-phrase points are flagged
        tr.save(c, 1, 2, plan={"out_bar": 30, "in_bar": 2, "bars": 16})
        moved = tr.evaluate(c, 1, 2)
        assert moved["plan"] == {"out_bar": 30, "in_bar": 2, "bars": 16} and moved["custom_plan"]
        assert "phrase_mismatch" in [f["id"] for f in moved["flags"]]
        tr.save(c, 1, 2, reset_plan=True)
        assert tr.evaluate(c, 1, 2)["plan"] == good["plan"]


def test_vocal_overlap(lib):
    db, tr, _ = lib
    with db.session() as c:
        e = tr.evaluate(c, 4, 5)
        assert "vocal_overlap" in [f["id"] for f in e["flags"]]
        assert tr.evaluate(c, 1, 2)["criteria"]["vocals"] == 1.0


def test_set_transitions(lib):
    db, tr, _ = lib
    from djint import sets
    with db.session() as c:
        sid = sets.create(c, "S", "warm_up")
        n = len(sets.load(c, sid)["slots"])
        sets.set_slots(c, sid, [1, 2, None, 3] + [None] * (n - 4))
        r = tr.for_set(c, sets.load(c, sid))
        assert [(p["from_slot"], p["to_slot"], p["adjacent"]) for p in r["pairs"]] == [(0, 1, True), (1, 3, False)]
        assert r["weakest"][0] == (1, 3)


def _onsets(x: np.ndarray, start: float, end: float) -> np.ndarray:
    """Kick onset times (s) in [start, end): first sample of each burst above a threshold."""
    m = np.abs(x[:, 0])
    i0, i1 = int(start * SR), int(end * SR)
    seg = m[i0:i1] > 0.15
    on = np.flatnonzero(seg[1:] & ~seg[:-1]) + 1
    keep, last = [], -10 ** 9
    for o in on:  # one onset per kick (ignore re-crossings inside the decaying burst)
        if o - last > 0.2 * SR:
            keep.append(o)
            last = o
    return (np.array(keep) + i0) / SR


@pytest.mark.slow
@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
@pytest.mark.parametrize("stretch", ["keylock", "vinyl"])
def test_preview_aligns_beats(lib, stretch):
    db, tr, pv = lib
    import soundfile as sf
    from djint import config
    with db.session() as c:
        plan = {"out_bar": 32, "in_bar": 16, "bars": 8}
        # a cut at the start of the overlap: from there on only B plays, so every kick heard is B's
        r = pv.render(c, 1, 2, plan, approach="cut", swap=0, stretch=stretch, pre_bars=4, post_bars=4, phase_correct=False)
    x, sr = sf.read(config.PREVIEW_DIR / r["url"].rsplit("/", 1)[1])
    assert sr == SR and abs(len(x) / SR - r["duration"]) < 0.01
    period_a = 60 / 128
    assert r["speed"]["b"] == pytest.approx(128 / 126, abs=1e-3)
    # A's kicks before the overlap: on A's grid, starting at render time 0
    on_a = _onsets(x, 0, r["overlap"][0] - 0.05)
    assert np.allclose(on_a - on_a[0], period_a * np.arange(len(on_a)), atol=0.004)
    assert on_a[0] < 0.005
    # B's kicks after the cut continue A's grid (B stretched from 126 to 128 BPM)
    on_b = _onsets(x, r["overlap"][0] - 0.02, r["duration"] - 0.5)
    expect = r["overlap"][0] + period_a * np.arange(len(on_b))
    assert len(on_b) >= 40
    assert np.abs(on_b - expect).max() < 0.012, np.abs(on_b - expect).max()


@pytest.mark.slow
@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
def test_preview_blend_automation(lib):
    db, tr, pv = lib
    import soundfile as sf
    from djint import config
    with db.session() as c:
        r = pv.render(c, 1, 2, {"out_bar": 32, "in_bar": 0, "bars": 16}, approach="blend", gain_b_db=-3)
        r2 = pv.render(c, 1, 2, {"out_bar": 32, "in_bar": 0, "bars": 16}, approach="blend", gain_b_db=-3)
    assert r2["cached"] and r2["url"] == r["url"]
    assert r["gain_b_db"] == -3 and r["loudness_match_db"] == 0.0
    a = r["automation"]
    # B has no bass until the swap; A has no bass after it; B fully in by the swap, A out by the end
    lo_b = dict(a["b"]["low"])
    assert lo_b[r["swap"]] == 0 and a["b"]["low"][-1][1] == 1
    assert a["a"]["low"][-1] == (round(r["swap"] + 0.05, 4), 0.0)
    assert a["a"]["mid"][-1] == (r["overlap"][1], 0.0)
    x, _ = sf.read(config.PREVIEW_DIR / r["url"].rsplit("/", 1)[1])
    assert np.abs(x).max() <= 10 ** (-1 / 20) + 1e-3      # never clips
    # the 55 Hz kick (all "low" band) of B is silent before the swap: only A's kicks there
    period_a = 60 / 128
    on = _onsets(x, r["overlap"][0] - 0.02, r["swap"] - 0.05)
    rel = (on - r["overlap"][0]) / period_a
    assert np.allclose(rel, np.round(rel), atol=0.02), (r["overlap"], r["swap"], rel[:8])


@pytest.mark.slow
@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
def test_kick_alignment_corrects_a_misplaced_grid(lib):
    """B's beat grid is stored 60 ms late (an analysis error). Aligned on the grids alone, B's kicks
    land 60 ms early; with kick alignment the render measures the kicks and fixes it."""
    db, tr, pv = lib
    import soundfile as sf
    from djint import config
    z = dict(np.load(config.FEATURE_DIR / "2.npz"))
    z["grid"] = z["grid"] + 0.060
    z["bar_t"] = z["grid"][::4]
    np.savez(config.FEATURE_DIR / "2.npz", **z)
    plan = {"out_bar": 32, "in_bar": 16, "bars": 8}
    period_a = 60 / 128
    errs = {}
    with db.session() as c:
        for pc in (False, True):
            r = pv.render(c, 1, 2, plan, approach="cut", swap=0, stretch="vinyl", pre_bars=8, post_bars=8, phase_correct=pc)
            x, _ = sf.read(config.PREVIEW_DIR / r["url"].rsplit("/", 1)[1])
            on_b = _onsets(x, r["overlap"][0] + 0.2, r["duration"] - 0.5)
            k = np.round((on_b - r["overlap"][0]) / period_a)
            errs[pc] = float(np.median(on_b - (r["overlap"][0] + k * period_a)))
            if pc:
                assert r["phase"]["shift_ms"] == pytest.approx(60, abs=3) and "B moved" in r["phase"]["note"]
    assert errs[False] == pytest.approx(-0.060, abs=0.003)
    assert abs(errs[True]) < 0.003
