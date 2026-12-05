"""Transition preview (Phase 6): renders the real audio of A mixing into B to a WAV file.

  * Both decks are decoded from the original files by FFmpeg (read-only) at 44.1 kHz stereo.
  * Tempo: one deck is the master; the other is time-stretched to it, either with key lock
    (FFmpeg `atempo`, a WSOLA stretcher: pitch stays, small artefacts on large changes) or like
    vinyl (resampled: no artefacts, pitch follows the tempo).
  * Beats: B's chosen downbeat is placed exactly on A's chosen downbeat, using each track's beat grid.
  * EQ: each deck is split into low / mid / high (zero-phase Butterworth crossovers at 200 Hz and
    2.5 kHz; the three bands sum back to the original exactly) and every band gets its own fader
    automation for the chosen approach.
  * Level: B is matched to A by integrated loudness (LUFS) plus your offset; the mix is scaled down
    if it would clip. Nothing is compressed or limited.

Nothing here writes to the music files. Renders go to <data>/previews and are a disposable cache.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess

import numpy as np

from . import config, explorer
from .transitions import bar_time, deck

SR = 44100
APPROACHES = {
    "blend": "Long blend with bass swap: B fades in without bass; on the swap bar the basslines change hands; A fades out.",
    "eq": "EQ blend: B's highs, then mids come in; the bass swaps; A's highs and mids go out.",
    "cut": "Cut on the phrase: A plays until the swap bar, then B takes over at once.",
}
LOW_HZ, HIGH_HZ = 200.0, 2500.0
MAX_CACHE = 40


def available() -> str | None:
    """None when previews can be rendered, otherwise the reason they cannot."""
    if shutil.which("ffmpeg") is None:
        return "FFmpeg is not installed (brew install ffmpeg); it decodes and time-stretches the preview audio"
    return None


def _filters(speed: float, stretch: str) -> list[str]:
    af = [f"aresample={SR}"]
    if abs(speed - 1) > 1e-6:
        if stretch == "vinyl":
            af += [f"asetrate={SR * speed:.6f}", f"aresample={SR}"]
        else:
            s = speed
            while s > 2.0:  # chained for very large changes
                af.append("atempo=2.0")
                s /= 2.0
            while s < 0.5:
                af.append("atempo=0.5")
                s /= 0.5
            af.append(f"atempo={s:.6f}")
    return af


def _ffmpeg(args: list[str], stdin: bytes | None = None) -> np.ndarray:
    r = subprocess.run(["ffmpeg", "-v", "error", "-nostdin" if stdin is None else "-y", *args,
                        "-ac", "2", "-ar", str(SR), "-f", "f32le", "-"], input=stdin, capture_output=True, timeout=120)
    if r.returncode != 0:
        raise RuntimeError(f"ffmpeg could not decode the audio: {r.stderr.decode(errors='replace')[:200]}")
    return np.frombuffer(r.stdout, np.float32).reshape(-1, 2)


_offsets: dict[float, float] = {}


def stretch_offset(speed: float) -> float:
    """How far (s) FFmpeg's key-lock stretcher moves transients, measured rather than assumed:
    a train of kick-like bursts at known times is stretched and the onsets are located.
    Negative = content comes out early. Cached per tempo ratio."""
    key = round(speed, 4)
    if abs(key - 1) < 1e-6:
        return 0.0
    if key in _offsets:
        return _offsets[key]
    times = 0.5 + 0.45 * np.arange(8)
    n = int(4.5 * SR)
    x = np.zeros(n, np.float32)
    t = np.arange(int(0.12 * SR)) / SR
    kick = (np.sin(2 * np.pi * 55 * t) * np.exp(-t * 35)).astype(np.float32)
    for tt in times:
        i = int(round(tt * SR))
        x[i:i + len(kick)] += kick
    pcm = np.column_stack([x, x]).astype(np.float32).tobytes()
    y = _ffmpeg(["-f", "f32le", "-ar", str(SR), "-ac", "2", "-i", "pipe:0", "-af", ",".join(_filters(speed, "keylock"))], pcm)[:, 0]
    offs = []
    for tt in times:
        e = tt / speed
        i0, i1 = int(max(0, e - 0.08) * SR), int((e + 0.08) * SR)
        seg = np.abs(y[i0:i1])
        if seg.size and seg.max() > 0.3:
            offs.append((i0 + int(np.flatnonzero(seg > 0.5 * seg.max())[0])) / SR - e)
    # the same detector on the unstretched kick gives its own rise time; subtract it
    rise = int(np.flatnonzero(np.abs(kick) > 0.5 * np.abs(kick).max())[0]) / SR
    off = float(np.median(offs)) - rise if offs else 0.0
    _offsets[key] = off
    return off


def _decode(path: str, start: float, dur: float, speed: float, stretch: str) -> np.ndarray:
    """Decode [start, start+dur) of the file (seconds in the file's own time) and play it `speed`
    times faster. Returns float32 (n, 2) at SR, with sample 0 = `start`. Starts before 0 are padded
    with silence. With key lock, a short lead-in is decoded and trimmed so the stretcher's own
    timing offset (measured by stretch_offset) is compensated."""
    lead = 0.25 if (stretch == "keylock" and abs(speed - 1) > 1e-6) else 0.0
    s0 = start - lead
    pad = max(0.0, -s0)
    s0 = max(0.0, s0)
    d = max(0.0, dur + lead - pad)
    x = _ffmpeg(["-ss", f"{s0:.6f}", "-t", f"{d:.6f}", "-i", path, "-af", ",".join(_filters(speed, stretch))])
    if pad > 0:
        x = np.vstack([np.zeros((int(round(pad / speed * SR)), 2), np.float32), x])
    if lead:
        drop = int(round((lead / speed + stretch_offset(speed)) * SR))
        x = x[max(0, drop):] if drop >= 0 else np.vstack([np.zeros((-drop, 2), np.float32), x])
    return x


def kick_offset(x: np.ndarray, beat: float, t_from: float, t_to: float) -> dict | None:
    """Where the kicks actually sit relative to a beat grid that starts at t=0 with period `beat`.
    For every beat in [t_from, t_to) the strongest low-band (<150 Hz) attack within half a beat is
    located; beats without a clear attack are skipped. Returns the median offset (s), its spread
    (interquartile range, s) and the number of beats, or None with fewer than 8 clear kicks."""
    from scipy.signal import butter, sosfiltfilt
    i0, i1 = int(max(0.0, t_from) * SR), int(min(len(x) / SR, t_to) * SR)
    if i1 - i0 < int(8 * beat * SR):
        return None
    lo = sosfiltfilt(butter(4, 150, "low", fs=SR, output="sos"), x[i0:i1].mean(1))
    k = int(0.004 * SR)
    env = np.convolve(np.abs(lo), np.ones(k) / k, mode="same")
    att = np.maximum(np.diff(env, prepend=env[0]), 0)
    h = int(beat / 2 * SR)
    offs = []
    for j in range(int(np.ceil(t_from / beat)), int(t_to / beat)):
        c = int(round(j * beat * SR)) - i0
        seg = att[c - h: c + h]
        if c - h < 0 or len(seg) < 2 * h or seg.max() <= 0 or seg.max() < 4 * seg.mean():
            continue
        offs.append((int(np.argmax(seg)) - h) / SR)
    if len(offs) < 8:
        return None
    q1, med, q3 = np.percentile(offs, [25, 50, 75])
    return {"offset": float(med), "spread": float(q3 - q1), "n": len(offs)}


def _bands(x: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    from scipy.signal import butter, sosfiltfilt
    lo = sosfiltfilt(butter(4, LOW_HZ, "low", fs=SR, output="sos"), x, axis=0)
    hi = sosfiltfilt(butter(4, HIGH_HZ, "high", fs=SR, output="sos"), x, axis=0)
    return lo, x - lo - hi, hi


def _env(points: list[tuple[float, float]], n: int) -> np.ndarray:
    """Piecewise-linear fader curve from (seconds, gain) points, held flat outside them."""
    t = np.arange(n) / SR
    ts, gs = zip(*points)
    return np.interp(t, ts, gs).astype(np.float32)


def automation(approach: str, pre_s: float, bar: float, L: int, swap: float, total: float) -> dict:
    """Fader points (seconds in the render, gain 0..1) for each deck and band."""
    t0, t1 = pre_s, pre_s + L * bar          # overlap start / end
    ts = t0 + swap * bar                     # swap downbeat
    q = 0.05                                 # a 50 ms ramp makes an instant change click-free
    if approach == "cut":
        A = {"low": [(0, 1), (ts, 1), (ts + q, 0)], "mid": [(0, 1), (ts, 1), (ts + q, 0)], "high": [(0, 1), (ts, 1), (ts + q, 0)]}
        B = {"low": [(0, 0), (ts, 0), (ts + q, 1)], "mid": [(0, 0), (ts, 0), (ts + q, 1)], "high": [(0, 0), (ts, 0), (ts + q, 1)]}
    elif approach == "eq":
        h = (ts - t0) / 2
        A = {"high": [(0, 1), (ts, 1), (ts + (t1 - ts) / 2, 0)], "mid": [(0, 1), (ts, 1), (t1, 0)],
             "low": [(0, 1), (ts - bar / 4, 1), (ts, 0)]}
        B = {"high": [(0, 0), (t0, 0), (t0 + h, 1)], "mid": [(0, 0), (t0 + h, 0), (ts, 1)],
             "low": [(0, 0), (ts - bar / 4, 0), (ts, 1)]}
    else:  # blend
        A = {"low": [(0, 1), (ts, 1), (ts + q, 0)], "mid": [(0, 1), (ts, 1), (t1, 0)], "high": [(0, 1), (ts, 1), (t1, 0)]}
        B = {"low": [(0, 0), (ts, 0), (ts + q, 1)], "mid": [(0, 0), (t0, 0), (ts, 1)], "high": [(0, 0), (t0, 0), (ts, 1)]}
    for d in (A, B):
        for k in d:
            d[k] = [(round(float(a), 4), float(g)) for a, g in d[k]]
    return {"a": A, "b": B}


def render(conn, a_id: int, b_id: int, plan: dict, *, approach: str = "blend", gain_b_db: float = 0.0,
           swap: float | None = None, master: str = "a", stretch: str = "keylock", pre_bars: int = 8,
           post_bars: int = 8, match_loudness: bool = True, phase_correct: bool = True, nudge_ms: float = 0.0) -> dict:
    why = available()
    if why:
        raise RuntimeError(why)
    if approach not in APPROACHES:
        raise ValueError(f"unknown approach {approach}")
    if master not in ("a", "b") or stretch not in ("keylock", "vinyl"):
        raise ValueError("master must be a or b; stretch keylock or vinyl")
    ix = explorer.index(conn)
    A, B = deck(conn, ix, a_id), deck(conn, ix, b_id)
    L = int(plan["bars"])
    out_bar, in_bar = int(plan["out_bar"]), int(plan["in_bar"])
    swap = float(L / 2 if swap is None else min(max(swap, 0), L))
    pre_bars, post_bars = int(min(max(pre_bars, 0), 32)), int(min(max(post_bars, 0), 32))
    gain_b_db = float(min(max(gain_b_db, -12), 12))
    nudge_ms = float(min(max(nudge_ms, -250), 250))

    # tempo: the slave deck plays `speed` times faster so its beat period matches the master's
    # (allowing half/double time: a 64 BPM grid against 128 BPM is matched beat-for-two-beats)
    M, S = (A, B) if master == "a" else (B, A)
    k = min((0.5, 1.0, 2.0), key=lambda m: abs(np.log(S["period"] / (M["period"] * m))))
    speed_s = S["period"] / (M["period"] * k)
    speeds = {"a": 1.0, "b": speed_s} if master == "a" else {"a": speed_s, "b": 1.0}
    bar = M["bar_s"]  # one bar of the master in render time
    # bars of each deck as heard in the render (equal to `bar` unless half/double time)
    a_bar = A["bar_s"] / speeds["a"]
    b_bar = B["bar_s"] / speeds["b"]

    pre_s = pre_bars * a_bar
    total = pre_s + L * bar + post_bars * b_bar
    # A: from pre_bars before its out_bar to the end of the overlap (plus a bar of release)
    a_start = bar_time(A, out_bar) - pre_bars * A["bar_s"]
    a_len = (pre_s + L * bar + bar) * speeds["a"]
    # B: from its in_bar downbeat, placed on A's out_bar downbeat
    b_start = bar_time(B, in_bar)
    b_len = (L * bar + post_bars * b_bar) * speeds["b"]

    lufs_a, lufs_b = A["a"].get("lufs"), B["a"].get("lufs")
    match_db = float(lufs_a - lufs_b) if match_loudness and lufs_a is not None and lufs_b is not None else 0.0
    match_db = float(min(max(match_db, -12), 12))

    key = hashlib.sha1(json.dumps([a_id, b_id, out_bar, in_bar, L, approach, round(gain_b_db, 1), round(swap, 2), master,
                                   stretch, pre_bars, post_bars, match_loudness, phase_correct, round(nudge_ms, 1), A["a"].get("analysis_version"),
                                   B["a"].get("analysis_version"), round(A["period"], 6), round(B["period"], 6)]).encode()).hexdigest()[:20]
    config.PREVIEW_DIR.mkdir(parents=True, exist_ok=True)
    out = config.PREVIEW_DIR / f"{key}.wav"
    auto = automation(approach, pre_s, bar, L, swap, total)
    info = {
        "url": f"/previews/{key}.wav", "approach": approach, "approach_note": APPROACHES[approach],
        "duration": round(total, 3), "bar_s": round(bar, 5), "pre_bars": pre_bars, "post_bars": post_bars, "bars": L,
        "overlap": [round(pre_s, 4), round(pre_s + L * bar, 4)], "swap": round(pre_s + swap * bar, 4), "swap_bar": swap,
        "master": master, "stretch": stretch, "speed": {k2: round(v, 5) for k2, v in speeds.items()},
        "tempo_change_pct": round((speed_s - 1) * 100, 2), "half_double": k != 1.0,
        "pitch_semitones": round(12 * float(np.log2(speed_s)), 2) if stretch == "vinyl" else 0.0,
        "gain_b_db": gain_b_db, "loudness_match_db": round(match_db, 1),
        "decks": {"a": {"start": round(a_start, 4), "out_bar": out_bar, "bar_s": round(a_bar, 5)},
                  "b": {"start": round(b_start, 4), "in_bar": in_bar, "bar_s": round(b_bar, 5),
                        "at": round(pre_s, 4)}},
        "automation": auto, "plan": {"out_bar": out_bar, "in_bar": in_bar, "bars": L},
        "nudge_ms": nudge_ms, "phase_correct": phase_correct,
    }
    meta = out.with_suffix(".json")
    if out.exists() and meta.exists():
        out.touch()
        return {**info, **json.loads(meta.read_text()), "cached": True}

    n = int(round(total * SR))
    xa = _decode(_path(conn, a_id), a_start, a_len, speeds["a"], stretch)
    xb = _decode(_path(conn, b_id), b_start, b_len, speeds["b"], stretch)
    mix = np.zeros((n, 2), np.float32)

    def place(x: np.ndarray, at_s: float, bands_auto: dict, gain: float):
        i0 = int(round(at_s * SR))
        m = min(len(x), n - i0)
        if m <= 0:
            return
        x = x[:m]
        lo, mid, hi = _bands(x)
        t_off = i0
        env = {name: _env(pts, n)[t_off:t_off + m, None] for name, pts in bands_auto.items()}
        mix[i0:i0 + m] += gain * (lo * env["low"] + mid * env["mid"] + hi * env["high"])

    # beat phase: grids can sit tens of ms off the actual kicks, differently per track. Measure where
    # each deck's kicks really are in the stretch being mixed and move B onto A's kicks.
    phase = {"shift_ms": 0.0, "note": None}
    if phase_correct:
        # measured where each deck plays its full beat: A before the overlap, B after it
        # (falling back to the overlap itself when the pre/post roll is short)
        ka = kick_offset(xa, a_bar / 4, 0.0, pre_s) if pre_bars >= 4 else None
        ka = ka or kick_offset(xa, a_bar / 4, 0.0, pre_s + L * bar)
        kb = kick_offset(xb, b_bar / 4, L * bar, L * bar + post_bars * b_bar) if post_bars >= 4 else None
        kb = kb or kick_offset(xb, b_bar / 4, 0.0, L * bar + post_bars * b_bar)
        steady = [k is not None and k["spread"] <= 0.025 for k in (ka, kb)]
        if all(steady):
            sh = ka["offset"] - kb["offset"]
            if abs(sh) <= 0.15:
                phase["shift_ms"] = round(sh * 1000, 1)
                phase["note"] = (f"B moved {phase['shift_ms']:+.0f} ms so its kicks land on A's: the beat grids put them that far "
                                 f"apart (kicks measured on {ka['n']} and {kb['n']} beats)")
            else:
                phase["note"] = f"the kicks look {sh * 1000:+.0f} ms apart, too far to be a grid error: aligned on the beat grids only"
        else:
            who = " and ".join(n for n, ok in zip(("A's", "B's"), steady) if not ok)
            phase["note"] = f"no steady kick to measure in {who} part of the mix: aligned on the beat grids only"
    shift = phase["shift_ms"] / 1000 + nudge_ms / 1000
    place(xa, 0.0, auto["a"], 1.0)
    b_at = pre_s + shift
    if b_at < 0:
        xb, b_at = xb[int(round(-b_at * SR)):], 0.0
    place(xb, b_at, auto["b"], float(10 ** ((match_db + gain_b_db) / 20)))
    peak = float(np.abs(mix).max()) if n else 0.0
    scale_db = 0.0
    lim = 10 ** (-1 / 20)  # -1 dBFS
    if peak > lim:
        scale_db = 20 * np.log10(lim / peak)
        mix *= lim / peak
    import soundfile as sf
    sf.write(out, mix, SR, subtype="PCM_16")
    extra = {"peak_scale_db": round(scale_db, 1), "phase": phase, "b_shift_ms": round(shift * 1000, 1)}
    meta.write_text(json.dumps(extra))
    _prune()
    return {**info, **extra, "cached": False}


def _path(conn, tid: int) -> str:
    r = conn.execute("SELECT path FROM tracks WHERE id=?", (tid,)).fetchone()
    if r is None:
        raise ValueError(f"track {tid} not found")
    return r["path"]


def _prune() -> None:
    files = sorted(config.PREVIEW_DIR.glob("*.wav"), key=lambda p: p.stat().st_mtime)
    for p in files[:-MAX_CACHE]:
        p.unlink(missing_ok=True)
        p.with_suffix(".json").unlink(missing_ok=True)
