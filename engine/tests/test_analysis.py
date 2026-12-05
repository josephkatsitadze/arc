"""Analysis tests: key notation, and the full analyzer on synthetic audio with known ground truth."""
from __future__ import annotations

import numpy as np
import pytest

from djint.analysis.keys import name, parse, relation


@pytest.mark.parametrize("text,cam", [
    ("8A", "8A"), ("08A", "8A"), ("1m", "8A"), ("2m", "9A"), ("1d", "8B"), ("Am", "8A"), ("A minor", "8A"),
    ("G Minor", "6A"), ("F#m", "11A"), ("Gbm", "11A"), ("Bbm", "3A"), ("A#m", "3A"), ("C", "8B"),
    ("Ebmaj", "5B"), ("Dmin", "7A"),
    ("eyJrZXkiOiIxMUIiLCJzb3VyY2UiOiJtaXhlZGlua2V5IiwiYWxnb3JpdGhtIjo5NH0=", "11B"),  # Mixed In Key
    ("nonsense", None), ("", None),
])
def test_parse_key(text, cam):
    assert parse(text) == cam


def test_key_relations_and_names():
    assert name("8A") == "Am" and name("8B") == "C" and name("11A") == "F#m"
    assert relation("8A", "8B") == "relative"
    assert relation("8A", "9A") == "fifth" and relation("12A", "1A") == "fifth"
    assert relation("8A", "11B") == "parallel"  # A minor / A major
    assert relation("8A", "3B") == "other"


def _techno(path, bpm=128.0, bars=96, breakdown=(40, 56), sr=44100):
    """Kick on every beat, offbeat hats, a sustained A-minor pad; kick muted in the breakdown."""
    import soundfile as sf
    beat = 60 / bpm
    n = int(bars * 4 * beat * sr) + sr
    y = np.zeros(n, np.float32)
    t = np.arange(int(0.25 * sr)) / sr
    kick = (np.sin(2 * np.pi * (50 + 120 * np.exp(-t * 30)) * t) * np.exp(-t * 14)).astype(np.float32)
    rng = np.random.default_rng(0)
    hat = (rng.standard_normal(int(0.04 * sr)) * np.exp(-np.arange(int(0.04 * sr)) / sr * 120) * 0.25).astype(np.float32)
    for b in range(bars * 4):
        s = int(b * beat * sr)
        bar = b // 4
        if not (breakdown[0] <= bar < breakdown[1]):
            y[s: s + len(kick)] += kick
        o = int((b + 0.5) * beat * sr)
        y[o: o + len(hat)] += hat
    tt = np.arange(n) / sr
    pad = sum(np.sin(2 * np.pi * f * tt) for f in (220.0, 261.63, 329.63)) * 0.06  # A C E
    y += pad.astype(np.float32)
    sf.write(path, np.stack([y, y], 1) * 0.5, sr, subtype="PCM_16")


@pytest.mark.slow
def test_analyzer_on_synthetic_techno(tmp_path):
    pytest.importorskip("essentia")
    from djint.analysis.analyzer import analyze
    wav = tmp_path / "loop.wav"
    _techno(wav)
    r = analyze(str(wav), str(tmp_path / "f.npz"))
    assert abs(r["bpm"] - 128.0) < 0.05, r["bpm"]
    assert r["bpm_confidence"] > 0.6
    assert r["tempo_stable"] == 1
    assert r["key"] in ("8A", "8B")  # A minor (or its relative C major)
    # 16 of 96 bars have no kick
    assert 0.75 < r["kick_coverage"] < 0.9, r["kick_coverage"]
    assert r["swing"] is None or r["swing"] < 0.29  # programmed straight
    z = np.load(tmp_path / "f.npz")
    kick = z["bar_kick"]
    t = z["bar_t"]
    beat = 60 / 128.0
    in_break = (t >= 41 * 4 * beat) & (t < 55 * 4 * beat)
    assert kick[in_break].mean() < 0.1 and kick[~in_break].mean() > 0.85
