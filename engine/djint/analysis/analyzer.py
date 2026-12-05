"""Measurement layer: decode one file and measure it.

Produces *raw* measurements only (BPM, beat grid, key, loudness, per-bar features,
groove statistics, section boundaries). Scores such as Energy 1-10 and Drive 1-10
are NOT made here: they are computed later by djint.dna, calibrated against the
whole library, so they can be re-tuned without decoding audio again.

Runs inside worker processes. Music files are only read.
"""
from __future__ import annotations

import os

os.environ.setdefault("OMP_NUM_THREADS", "1")  # one core per worker process
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

import time
from pathlib import Path

import numpy as np

ANALYSIS_VERSION = "4"
SR = 22050          # feature-analysis sample rate
HOP = 512           # ~23 ms frames
WAVE_FPS = SR / HOP

BANDS = {  # Hz
    "sub": (20, 60), "kick": (40, 120), "low": (60, 250), "lowmid": (250, 500),
    "mid": (500, 2000), "high": (2000, 8000), "air": (8000, 11025),
}


# ---------------------------------------------------------------- rhythm ---
def fit_grid(ticks: np.ndarray, duration: float) -> dict:
    """Fit a constant-tempo grid through detected beats.

    1. find the longest run of consistently spaced beats, fit a line;
    2. assign every detected beat to its nearest grid index, drop outliers (>30 ms), refit.
    A constant-tempo fit is accurate for most house/techno; drift is reported, not hidden.
    """
    b = np.asarray(ticks, dtype=float)
    if len(b) < 16:
        return {"ok": False}
    ibi = np.diff(b)
    med = np.median(ibi)
    ok = np.abs(ibi - med) < 0.08 * med
    best = cur = start = bs = 0
    for i, v in enumerate(ok):
        if v:
            if cur == 0:
                start = i
            cur += 1
            if cur > best:
                best, bs = cur, start
        else:
            cur = 0
    seg = b[bs: bs + best + 1]
    slope, icpt = np.polyfit(np.arange(len(seg)), seg, 1)
    for _ in range(3):  # robust refit over the whole track
        idx = np.round((b - icpt) / slope)
        resid = b - (icpt + slope * idx)
        keep = np.abs(resid) < 0.03
        if keep.sum() < 16:
            break
        slope, icpt = np.polyfit(idx[keep], b[keep], 1)
    idx = np.round((b - icpt) / slope)
    resid = b - (icpt + slope * idx)
    keep = np.abs(resid) < 0.03
    coverage = float(keep.mean())
    jitter = float(np.std(resid[keep]) * 1000) if keep.any() else 99.0

    # tempo stability: fit halves separately
    stable, drift = True, 0.0
    ki, kb = idx[keep], b[keep]
    if len(kb) > 64:
        h = len(kb) // 2
        s1 = np.polyfit(ki[:h], kb[:h], 1)[0]
        s2 = np.polyfit(ki[h:], kb[h:], 1)[0]
        drift = float(abs(60 / s1 - 60 / s2))
        stable = drift < 0.15

    # first grid beat at or after 0
    k0 = int(np.ceil(-icpt / slope))
    first = icpt + slope * k0
    n = int((duration - first) / slope) + 1
    grid = first + slope * np.arange(max(n, 0))
    return {"ok": True, "bpm": 60.0 / slope, "period": slope, "first": float(first), "grid": grid,
            "coverage": coverage, "jitter_ms": jitter, "stable": stable, "drift_bpm": drift}


# ---------------------------------------------------------------- kick & swing ---
def kick_envelope(mono44: np.ndarray) -> np.ndarray:
    """Low-passed (<110 Hz) amplitude envelope in dB at 1 ms resolution."""
    import scipy.signal as ss
    sos = ss.butter(4, 110, "lowpass", fs=44100, output="sos")
    lp = np.abs(ss.sosfiltfilt(sos, mono44))
    # true 1 ms bins: 44.1 samples each (a fixed 44 would drift ~0.23%, ~400 ms by minute 3)
    starts = (np.arange(int(len(lp) / 44.1)) * 44.1).astype(np.int64)
    env = np.maximum.reduceat(lp, starts)
    # trailing 15 ms maximum: longer than one cycle of a 40-110 Hz kick, so the envelope follows
    # the kick's body instead of every half-wave; trailing keeps the attack time where it is
    from numpy.lib.stride_tricks import sliding_window_view
    env = sliding_window_view(np.concatenate([np.full(14, env[0]), env]), 15).max(axis=1)
    db = 20 * np.log10(env + 1e-9)
    # floor 40 dB under the loud parts: below that, dB "rises" are just noise
    return np.maximum(db, np.percentile(db, 99) - 40)


def detect_kicks(env_db: np.ndarray, grid: np.ndarray, period: float) -> tuple[np.ndarray, np.ndarray]:
    """A beat has a kick when low-frequency energy rises sharply just after it (>7 dB from the
    quietest point before the rise), is loud relative to the track (within 20 dB of its 99th
    percentile) and dips again before the next beat (>3 dB) -- which separates kicks from
    sustained sub-bass while tolerating rolling basslines.
    The sub-110 Hz body of a kick arrives 10-80 ms after the transient a beat grid sits on
    (the pitch sweep starts above the filter), so the rise is searched for in that window."""
    top = np.percentile(env_db, 99)
    p = period * 1000
    n = len(env_db)
    has, strength = np.zeros(len(grid), bool), np.zeros(len(grid))
    for i, t in enumerate(grid):
        c = int(t * 1000)
        lo = c - int(0.25 * p)
        if c + int(0.9 * p) >= n or lo < 0:
            continue
        j = c - 15 + int(np.argmax(env_db[c - 15: c + 90]))
        peak = env_db[j]
        before = env_db[lo: max(lo + 1, j - 4)].min()
        after = env_db[j + int(0.1 * p): c + int(0.9 * p)].min()
        strength[i] = peak - before
        has[i] = (peak - before > 7) and (peak > top - 20) and (peak - after > 3)
    return has, strength


def align_to_kick(env_db: np.ndarray, grid: np.ndarray, period: float) -> tuple[np.ndarray, float]:
    """Beat trackers sometimes lock onto offbeat hi-hats: right tempo, grid half a beat late.
    In house/techno the kick defines the beat, so the grid is also tried shifted by the metrical
    errors a tracker makes (half a beat, a quarter either way) and moved only when kicks are then
    found on far more beats (+0.25 of all beats and 1.5x as many). Small offsets are left alone:
    the tracker sits on the transient, which is where a cue belongs."""
    if len(grid) < 32:
        return grid, 0.0
    p = period * 1000
    base = detect_kicks(env_db, grid, period)[0].mean()
    half = int(round(p / 2))
    covs = {off: detect_kicks(env_db, grid + off / 1000.0, period)[0].mean()
            for off in (half, int(round(p / 4)), -int(round(p / 4)))}
    best = max(covs, key=covs.get)
    if covs[half] >= covs[best] - 0.05:  # near-tie: offbeat lock is by far the common failure
        best = half
    best_cov = covs[best]
    if not (best_cov >= base + 0.25 and best_cov >= 1.5 * base):
        return grid, 0.0
    # second, independent check: where does the low end rise in the median beat of the loud parts?
    at = _median_rise(env_db, grid, period)
    if at is None or abs(_wrap(at - best, p)) >= abs(_wrap(at, p)):
        return grid, 0.0
    return grid + best / 1000.0, float(best)


def _wrap(ms: float, p: float) -> float:
    return (ms + p / 2) % p - p / 2


def _median_rise(env_db: np.ndarray, grid: np.ndarray, period: float) -> float | None:
    """Offset (ms, within +-half a beat) of the steepest low-band rise in the median beat."""
    pp = int(period * 1000)
    idx = (grid * 1000).astype(int)
    idx = idx[(idx > pp) & (idx < len(env_db) - pp)]
    if len(idx) < 16:
        return None
    m = np.array([env_db[i - pp // 2: i + pp // 2] for i in idx])
    loud = m.max(1) > np.percentile(env_db, 99) - 12
    if loud.sum() < 16:
        return None
    prof = np.median(m[loud], axis=0)
    rise = prof[15:] - prof[:-15]
    return float(int(np.argmax(rise)) + 7 - pp // 2)


def measure_swing(y: np.ndarray, grid: np.ndarray, period: float) -> np.ndarray:
    """Where the off-sixteenths actually land, as a fraction of a beat after each eighth note.
    0.25 = straight sixteenths, ~0.33 = triplet shuffle. ~6 ms resolution."""
    import librosa
    hop = 128
    env = librosa.onset.onset_strength(y=y, sr=SR, hop_length=hop, n_fft=1024, n_mels=40)
    fps = SR / hop
    thr = np.percentile(env, 80)
    out = []
    for t in grid:
        for base in (0.0, 0.5):
            a = int((t + (base + 0.17) * period) * fps)
            b = int((t + (base + 0.40) * period) * fps)
            if b >= len(env) - 1 or b - a < 3:
                continue
            w = env[a:b]
            j = int(np.argmax(w))
            if 0 < j < len(w) - 1 and w[j] > thr:  # a real local peak, not a window edge
                out.append(((a + j) / fps - t) / period - base)
    return np.array(out)


# ---------------------------------------------------------------- helpers ---
def _band_mask(freqs, lo, hi):
    return (freqs >= lo) & (freqs < hi)


def _frames(t: np.ndarray | float) -> np.ndarray:
    return np.round(np.asarray(t) * SR / HOP).astype(int)


def _window_max(x: np.ndarray, centers: np.ndarray, half: int) -> np.ndarray:
    out = np.zeros(len(centers))
    n = len(x)
    for i, c in enumerate(centers):
        a, b = max(0, c - half), min(n, c + half + 1)
        out[i] = x[a:b].max() if b > a else 0.0
    return out


def _novelty(ssm: np.ndarray, k: int) -> np.ndarray:
    """Foote novelty with a Gaussian-tapered checkerboard kernel of half-size k."""
    n = len(ssm)
    g = np.exp(-0.5 * (np.linspace(-1.5, 1.5, 2 * k) ** 2))
    kern = np.outer(g, g) * np.kron(np.array([[1, -1], [-1, 1]]), np.ones((k, k)))
    pad = np.pad(ssm, k, mode="edge")
    return np.array([np.sum(pad[i: i + 2 * k, i: i + 2 * k] * kern) for i in range(n)])


# ---------------------------------------------------------------- main -----
def analyze(path: str, out_npz: str) -> dict:
    import essentia
    import essentia.standard as es
    import librosa

    essentia.log.warningActive = False
    essentia.log.infoActive = False
    t0 = time.time()

    # --- decode (Essentia's loader decodes via its bundled FFmpeg; read-only) ---
    stereo, sr_in, nch, _, _, _ = es.AudioLoader(filename=path)()
    if stereo.shape[0] < sr_in * 10:
        raise ValueError("audio shorter than 10 s")
    duration = stereo.shape[0] / sr_in
    peak = float(np.max(np.abs(stereo)))
    _, short_term, lufs, lra = es.LoudnessEBUR128(sampleRate=sr_in, hopSize=0.1)(stereo)
    short_term = np.asarray(short_term)
    mono = np.mean(stereo, axis=1).astype(np.float32)
    del stereo
    mono44 = mono if sr_in == 44100 else es.Resample(inputSampleRate=sr_in, outputSampleRate=44100)(mono)
    y = es.Resample(inputSampleRate=44100, outputSampleRate=SR)(mono44)

    # --- tempo & beat grid ---
    bpm_raw, ticks, bpm_conf, _, _ = es.RhythmExtractor2013(method="multifeature")(mono44)
    g = fit_grid(np.asarray(ticks), duration)
    if g["ok"] and g["coverage"] >= 0.35:
        bpm, grid, period = g["bpm"], g["grid"], g["period"]
    else:  # no usable constant grid (beatless / free tempo): keep raw ticks, flag low confidence
        bpm, grid = float(bpm_raw), np.asarray(ticks, dtype=float)
        period = 60.0 / bpm if bpm > 0 else 0.5
    ess_c = min(1.0, float(bpm_conf) / 3.5)
    cov = g.get("coverage", 0.0)
    jit = g.get("jitter_ms", 99.0)
    bpm_confidence = float(np.clip(0.4 * ess_c + 0.4 * cov + 0.2 * max(0.0, 1 - jit / 40), 0, 1))
    if not g.get("stable", True):
        bpm_confidence *= 0.7

    # --- key: two EDM-tuned profiles; disagreement lowers confidence ---
    from .keys import relation, to_camelot
    k1, s1, st1 = es.KeyExtractor(profileType="edma")(mono44)
    k2, s2, st2 = es.KeyExtractor(profileType="bgate")(mono44)
    kick_env = kick_envelope(mono44)
    del mono44
    cam1, cam2 = to_camelot(k1, s1), to_camelot(k2, s2)
    agree = relation(cam1, cam2)
    key_conf = float(st1) * {"same": 1.0, "relative": 0.8, "fifth": 0.7}.get(agree or "", 0.55)

    # --- spectral frame features ---
    S = np.abs(librosa.stft(y, n_fft=2048, hop_length=HOP)) ** 2
    freqs = librosa.fft_frequencies(sr=SR, n_fft=2048)
    band = {k: S[_band_mask(freqs, *v)].sum(axis=0) + 1e-10 for k, v in BANDS.items()}
    total = S.sum(axis=0) + 1e-10
    n_frames = S.shape[1]
    mel = librosa.feature.melspectrogram(S=S, sr=SR, n_mels=64)
    mel_db = librosa.power_to_db(mel, ref=np.max)
    onset_env = librosa.onset.onset_strength(S=mel_db, sr=SR, hop_length=HOP)
    H, P = librosa.decompose.hpss(mel, kernel_size=17)
    perc = P.sum(axis=0) / (H.sum(axis=0) + P.sum(axis=0) + 1e-10)
    centroid = librosa.feature.spectral_centroid(S=np.sqrt(S), sr=SR)[0]
    low_lin = band["low"] + band["sub"]
    onsets = librosa.onset.onset_detect(onset_envelope=onset_env, sr=SR, hop_length=HOP, units="frames")
    onset_mask = np.zeros(n_frames)
    onset_mask[onsets[onsets < n_frames]] = 1

    # waveform overview: 3 bands, ~43 points/s, 0-255
    wl = np.sqrt(band["sub"] + band["low"])
    wm = np.sqrt(band["lowmid"] + band["mid"])
    wh = np.sqrt(band["high"] + band["air"])
    wmax = max(wl.max(), wm.max(), wh.max(), 1e-9)
    wave = np.stack([wl, wm, wh]) / wmax
    wave = (np.clip(wave, 0, 1) ** 0.6 * 255).astype(np.uint8)

    # --- per-beat measurements on the grid ---
    beat_f = _frames(grid)
    beat_f = beat_f[beat_f < n_frames - 2]
    grid = grid[: len(beat_f)]
    pf = max(1, int(round(period * SR / HOP)))      # frames per beat
    half = max(1, int(round(0.03 * SR / HOP)))
    grid, grid_shift = align_to_kick(kick_env, grid, period)
    grid = grid[(grid >= 0) & (grid < duration)]
    beat_f = _frames(grid)
    beat_f = beat_f[beat_f < n_frames - 2]
    grid = grid[: len(beat_f)]
    has_kick, kick_strength = detect_kicks(kick_env, grid, period)

    def at(frac):
        return _window_max(onset_env, np.clip(beat_f + int(round(frac * pf)), 0, n_frames - 1), half)
    o0, o25, o50, o75 = at(0), at(0.25), at(0.5), at(0.75)
    low_at = lambda frac: low_lin[np.clip(beat_f + int(round(frac * pf)), 0, n_frames - 1)]  # noqa: E731
    bass_fill_beat = (low_at(0.25) + low_at(0.5) + low_at(0.75)) / 3 / (low_at(0) + 1e-10)

    # swing: where do the 2nd/4th sixteenth onsets actually fall (0.25 = straight, ~0.33 = shuffle)
    swing_pos = measure_swing(y, grid, period)

    # --- downbeat phase: section changes tend to land on bar starts ---
    beat_mel = np.stack([mel_db[:, f: f + pf].mean(axis=1) for f in beat_f]) if len(beat_f) else np.zeros((0, 64))
    nb = len(beat_mel)
    nov_beat = np.zeros(nb)
    for i in range(4, nb - 4):
        a, b = beat_mel[i - 4: i].mean(0), beat_mel[i: i + 4].mean(0)
        nov_beat[i] = np.linalg.norm(a - b)
    kick_on = has_kick.astype(float)
    kick_change = np.abs(np.diff(kick_on, prepend=kick_on[0] if nb else 0))
    score = []
    for p in range(4):
        sel = (np.arange(nb) - p) % 4 == 0
        score.append(np.sum(nov_beat[sel] ** 2) + 4 * np.sum(kick_change[sel]))
    score = np.array(score)
    phase = int(np.argmax(score))
    srt = np.sort(score)[::-1]
    phase_conf = float((srt[0] - srt[1]) / (srt[0] + 1e-9)) if len(srt) > 1 else 0.0

    # --- bars ---
    bar_idx = np.arange(phase, nb - 3, 4)
    n_bars = len(bar_idx)
    if n_bars < 8:
        raise ValueError("too few bars detected for structural analysis")
    bt0 = grid[bar_idx]
    bt1 = np.append(bt0[1:], min(duration, bt0[-1] + 4 * period))
    st_t = np.arange(len(short_term)) * 0.1 + 3.0  # short-term window is 3 s, centred late

    def bar_mean(x, fr0, fr1):
        return np.array([x[a:max(b, a + 1)].mean() for a, b in zip(fr0, fr1)])
    f0, f1 = _frames(bt0), np.minimum(_frames(bt1), n_frames)
    bars = {
        "t": bt0,
        "loud": np.array([short_term[(st_t >= a) & (st_t < b)].mean() if np.any((st_t >= a) & (st_t < b)) else -70.0 for a, b in zip(bt0, bt1)]),
        "kick": np.array([has_kick[i: i + 4].mean() for i in bar_idx]),
        "kick_strength": np.array([kick_strength[i: i + 4].mean() for i in bar_idx]),
        "onset_rate": bar_mean(onset_mask, f0, f1) * (SR / HOP),
        "flux": bar_mean(onset_env, f0, f1),
        "high_share": bar_mean((band["high"] + band["air"]) / total, f0, f1),
        "low_share": bar_mean((band["sub"] + band["low"]) / total, f0, f1),
        "centroid": bar_mean(centroid, f0, f1),
        "perc": bar_mean(perc, f0, f1),
        "bass_fill": np.array([np.median(bass_fill_beat[i: i + 4]) for i in bar_idx]),
        "offbeat": np.array([(o50[i: i + 4].mean()) / (o0[i: i + 4].mean() + 1e-9) for i in bar_idx]),
    }
    bars["loud"] = np.where(np.isfinite(bars["loud"]), bars["loud"], -70.0)

    # --- structure: novelty on bar features, boundaries snapped to 4-bar phrases ---
    feat = np.column_stack([bars[k] for k in ("loud", "kick", "onset_rate", "high_share", "low_share", "centroid", "perc")]
                           + [np.stack([mel_db[:, a:max(b, a + 1)].mean(axis=1) for a, b in zip(f0, f1)])[:, ::4]])
    z = (feat - feat.mean(0)) / (feat.std(0) + 1e-9)
    zn = z / (np.linalg.norm(z, axis=1, keepdims=True) + 1e-9)
    nov = _novelty(zn @ zn.T, k=min(8, max(2, n_bars // 6)))
    nov = (nov - nov.min()) / (np.ptp(nov) + 1e-9)
    cand = [i for i in range(4, n_bars - 4) if nov[i] == nov[max(0, i - 4): i + 5].max() and nov[i] > 0.35]
    bounds = [0]
    for c in sorted(cand, key=lambda i: -nov[i]):
        s = int(round(c / 4) * 4)
        if all(abs(s - b) >= 8 for b in bounds) and 8 <= s <= n_bars - 4:
            bounds.append(s)
    bounds = sorted(bounds) + [n_bars]

    # --- track-level groove statistics (main = bars where the kick is established) ---
    main = bars["kick"] >= 0.75
    if main.sum() < 8:
        main = np.ones(n_bars, bool)
    oe = onset_env - onset_env.mean()
    ac0 = float(np.dot(oe, oe)) + 1e-9
    pulse = float(np.dot(oe[:-pf], oe[pf:]) / ac0) if pf < len(oe) else 0.0
    beats_main = np.concatenate([np.arange(i, i + 4) for i, m in zip(bar_idx, main) if m])
    beats_main = beats_main[beats_main < nb]
    sync = float(np.mean((o25[beats_main] + o75[beats_main]) / (o0[beats_main] + o50[beats_main] + 1e-9))) if len(beats_main) else 0.0

    np.savez_compressed(
        out_npz, version=ANALYSIS_VERSION, grid=grid.astype(np.float32), wave=wave, wave_fps=WAVE_FPS,
        bar_index=bar_idx, bounds=np.array(bounds), novelty=nov.astype(np.float32),
        **{f"bar_{k}": v.astype(np.float32) for k, v in bars.items()},
    )

    return {
        "analysis_version": ANALYSIS_VERSION,
        "seconds": round(time.time() - t0, 2),
        "duration": duration,
        "bpm": float(bpm), "bpm_raw": float(bpm_raw), "bpm_confidence": bpm_confidence,
        "bpm_half": float(bpm) / 2, "bpm_double": float(bpm) * 2,
        "grid_jitter_ms": jit, "grid_shift_ms": grid_shift, "grid_coverage": cov, "tempo_stable": int(g.get("stable", False)),
        "tempo_drift": g.get("drift_bpm", None), "first_beat": float(grid[0]) if len(grid) else None,
        "downbeat_phase": phase, "downbeat_confidence": phase_conf,
        "key": cam1, "key_strength": float(st1), "key_confidence": key_conf,
        "key_alt": cam2 if cam2 != cam1 else None, "key_agreement": agree,
        "lufs": float(lufs), "lra": float(lra), "peak_db": float(20 * np.log10(max(peak, 1e-9))),
        "centroid_hz": float(np.mean(bars["centroid"][main])), "low_share": float(np.mean(bars["low_share"][main])),
        "high_share": float(np.mean(bars["high_share"][main])), "perc_ratio": float(np.mean(bars["perc"][main])),
        "onset_rate": float(np.mean(bars["onset_rate"][main])),
        "kick_coverage": float(np.mean(bars["kick"] >= 0.75)), "pulse_clarity": pulse,
        "bass_fill": float(np.median(bars["bass_fill"][main])),
        "swing": float(np.median(swing_pos)) if len(swing_pos) > 32 else None,
        "swing_spread": float(np.subtract(*np.percentile(swing_pos, [75, 25]))) if len(swing_pos) > 32 else None,
        "offbeat": float(np.median(bars["offbeat"][main])), "syncopation": sync,
        "n_bars": int(n_bars),
    }


if __name__ == "__main__":
    import json
    import sys
    r = analyze(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "/tmp/djint-test.npz")
    print(json.dumps(r, indent=2))
