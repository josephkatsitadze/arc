"""Lossless check (synthetic spectra with known cut-offs) and the duplicates review / removal."""
from __future__ import annotations

import importlib
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from djint.analysis import quality as q
from test_transitions import lib  # noqa: F401  (fixture)

SR = 44100


def _music_like(seconds=30, sr=SR, cutoff=None, seed=1):
    """Pink-ish noise bursts (a beat), optionally brick-wall low-passed like a lossy encoder."""
    rng = np.random.default_rng(seed)
    n = seconds * sr
    x = rng.standard_normal(n)
    X = np.fft.rfft(x)
    f = np.fft.rfftfreq(n, 1 / sr)
    X /= np.maximum(f, 20) ** 0.5                       # -3 dB/octave
    X *= 1 / (1 + (f / 18000) ** 4)                    # gentle natural roll-off
    if cutoff:
        X[f > cutoff] = 0                              # the encoder's cliff
    y = np.fft.irfft(X, n)
    env = 0.4 + 0.6 * (np.sin(2 * np.pi * 2 * np.arange(n) / sr) > 0)   # loud/quiet passages
    y = y * env
    return (0.5 * y / np.max(np.abs(y))).astype(np.float32)


def _write(path: Path, y, sr=SR, subtype="PCM_16"):
    sf.write(path, np.stack([y, y], 1), sr, subtype=subtype)
    return str(path)


def test_genuine_has_no_lossy_traces(tmp_path):
    r = q.analyze(_write(tmp_path / "g.flac", _music_like()))
    assert r["verdict"] == "genuine", r


@pytest.mark.parametrize("cut,conf", [(16000, "high"), (18500, "medium")])
def test_lossy_cliff_is_found(tmp_path, cut, conf):
    r = q.analyze(_write(tmp_path / "l.flac", _music_like(cutoff=cut)))
    assert r["verdict"] == "lossy_source" and abs(r["cutoff_hz"] - cut) < 300 and r["confidence"] in (conf, "high"), r


def test_320_style_cutoff_is_only_suspect(tmp_path):
    r = q.analyze(_write(tmp_path / "s.flac", _music_like(cutoff=20100)))
    assert r["verdict"] == "suspect" and r["confidence"] == "low", r


def test_upsampled_and_padded(tmp_path):
    y = _music_like(sr=96000, cutoff=21500, seconds=20)
    r = q.analyze(_write(tmp_path / "u.flac", y, sr=96000, subtype="PCM_24"), bits_declared=24)
    assert r["verdict"] == "upsampled" and "upsampled" in r["flags"], r
    # 16-bit audio stored in a 24-bit file: the low 8 bits are never used
    y16 = np.round(_music_like(seconds=10) * 32767) / 32768
    r = q.analyze(_write(tmp_path / "p.wav", y16, subtype="PCM_24"), bits_declared=24)
    assert r["bits_used"] == 16 and "padded_bits" in r["flags"] and r["verdict"] == "padded", r


def test_silence_is_inconclusive(tmp_path):
    r = q.analyze(_write(tmp_path / "z.wav", np.zeros(SR * 5, np.float32)))
    assert r["verdict"] == "inconclusive"


def test_reencoded_mp3_judgement():
    e = {"ok": True, "cutoff_hz": 16000, "cliff_db": 50, "above_db": -90, "hf_db": -5, "content_top_hz": 16100}
    v = q.judge("mp3", SR, None, None, e, bitrate=320000)
    assert v["verdict"] == "lossy" and "reencoded" in v["flags"]


# ------------------------------------------------------------------ duplicates ---
@pytest.fixture()
def dups(lib, monkeypatch):  # noqa: F811
    db, _, _ = lib
    from djint import explorer, library, tidy
    for m in (library, explorer, tidy):
        importlib.reload(m)
    trashed = []

    def fake_trash(path):
        dest = Path(path).with_suffix(".trashed")
        Path(path).rename(dest)
        trashed.append(path)
        return str(dest)
    monkeypatch.setattr(tidy, "_to_trash", fake_trash)
    monkeypatch.setattr(explorer, "near_duplicates", lambda c: {"groups": []})
    with db.session() as c:
        for tid in (1, 2, 3):
            size = Path(c.execute("SELECT path FROM tracks WHERE id=?", (tid,)).fetchone()[0]).stat().st_size
            c.execute("UPDATE tracks SET audio_md5='same', format=?, sample_rate=44100, bit_depth=16, file_size=? WHERE id=?",
                      ("flac" if tid == 2 else "wav", size, tid))
        c.execute("INSERT INTO track_quality(track_id, quality_version, verdict, confidence) VALUES (1, 'q1', 'lossy_source', 'high')")
        c.execute("INSERT INTO track_quality(track_id, quality_version, verdict, confidence) VALUES (2, 'q1', 'genuine', 'medium')")
        c.execute("INSERT INTO sets(id, name, brief_json) VALUES (1, 'S', '{}')")
        c.execute("INSERT INTO set_slots(set_id, idx, track_id) VALUES (1, 0, 1)")
        c.execute("INSERT INTO track_user(track_id, rating) VALUES (1, 5)")
        c.execute("INSERT INTO hot_cues(track_id, num, start) VALUES (1, 0, 4.0)")
    return db, tidy, trashed


def test_review_suggests_the_genuine_lossless_copy(dups):
    db, tidy, _ = dups
    with db.session() as c:
        g = tidy.review(c)["groups"]
    assert len(g) == 1 and g[0]["keep"] == 2 and g[0]["certain"] and "no lossy traces" in g[0]["why"]


def test_keep_at_least_one_and_only_duplicates(dups):
    db, tidy, trashed = dups
    with db.session() as c:
        with pytest.raises(ValueError, match="keep at least one"):
            tidy.plan(c, [1, 2, 3])
        with pytest.raises(ValueError, match="not in a duplicate group"):
            tidy.plan(c, [4])
    assert trashed == []


def test_trash_moves_files_and_carries_your_data_over(dups):
    db, tidy, trashed = dups
    with db.session() as c:
        p = tidy.plan(c, [1, 3])
        assert {i["keep"]["id"] for i in p["items"]} == {2}
        assert any("set position" in w for w in p["items"][0]["warnings"])
        r = tidy.trash(c, [1, 3])
        assert r["moved"] == 2 and not r["failed"] and r["backup"]
        assert len(trashed) == 2 and not any(Path(t).exists() for t in trashed)
        assert c.execute("SELECT missing FROM tracks WHERE id=1").fetchone()[0] == 1
        assert c.execute("SELECT track_id FROM set_slots WHERE set_id=1").fetchone()[0] == 2
        assert c.execute("SELECT rating FROM track_user WHERE track_id=2").fetchone()[0] == 5
        assert c.execute("SELECT track_id FROM hot_cues").fetchone()[0] == 2
        assert c.execute("SELECT COUNT(*) FROM trash_log").fetchone()[0] == 2
        assert tidy.review(c)["count"] == 0           # one copy left: no longer a duplicate


def test_changed_file_is_not_trashed(dups):
    db, tidy, trashed = dups
    with db.session() as c:
        path = c.execute("SELECT path FROM tracks WHERE id=3").fetchone()[0]
        with open(path, "ab") as f:
            f.write(b"x")
        r = tidy.trash(c, [3])
    assert r["moved"] == 0 and "changed" in r["failed"][0]["error"] and trashed == []


def test_sound_alike_does_not_merge_a_different_mix(dups, monkeypatch):
    db, tidy, _ = dups
    from djint import explorer
    with db.session() as c:
        c.execute("UPDATE tracks SET title='Song (Long Mix)' WHERE id=4")
        monkeypatch.setattr(explorer, "near_duplicates",
                            lambda c: {"groups": [{"kind": "same audio", "similarity": 0.99, "tracks": [{"id": 1}, {"id": 4}]}]})
        groups = tidy.review(c)["groups"]
    assert all(4 not in {t["id"] for t in g["tracks"]} for g in groups)


def test_restore_puts_the_file_back(dups):
    db, tidy, trashed = dups
    with db.session() as c:
        tidy.trash(c, [3])
        log = tidy.trash_history(c)
        assert log[0]["can_restore"] and not Path(trashed[0]).exists()
        r = tidy.restore(c, [log[0]["id"]])
        assert r["restored"] == 1 and Path(trashed[0]).exists()
        assert c.execute("SELECT missing FROM tracks WHERE id=3").fetchone()[0] == 0
        assert tidy.restore(c, [log[0]["id"]])["failed"][0]["error"] == "already restored"


def test_native_trash_on_a_real_file(tmp_path):
    import sys
    if sys.platform != "darwin":
        pytest.skip("macOS only")
    from djint import macos
    f = tmp_path / "Ünïcode duplicate's copy.flac"
    f.write_bytes(b"x")
    where = macos.move_to_trash(str(f))
    try:
        assert not f.exists() and Path(where).exists()
    finally:
        Path(where).rename(f)
