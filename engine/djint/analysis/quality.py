"""Is a lossless file really lossless? A heuristic check, never proof.

Lossy encoders (MP3, AAC, Vorbis) remove everything above a fixed frequency and do it with a
very steep filter: a "cliff" of 30-60 dB within a few hundred hertz, at roughly 16 kHz for a
128 kbps MP3, 19-20.5 kHz at 256-320 kbps. A FLAC/WAV/AIFF decoded from such a file keeps that
cliff. Genuine recordings roll off gradually or reach the top of the band. So we measure the
spectrum's upper edge on loud passages and look for a cliff.

Also checked:
* upsampling: an 88.2/96 kHz file with nothing above ~24 kHz (within 60 dB of the midrange) was made
  from 44.1/48 kHz audio;
* padded bit depth: a 24-bit file whose samples only use 16 bits.

What it cannot tell: a 320 kbps MP3 transcode looks like a mastering filter at ~20 kHz, so that
case is reported as "possible", never as fact. Quiet or dull tracks with no high frequencies
cannot be judged and are reported as inconclusive.
"""
from __future__ import annotations

import time
from pathlib import Path

import numpy as np

QUALITY_VERSION = "q1"
LOSSLESS = {"flac", "wav", "aif", "aiff", "alac", "wv", "ape"}
MAX_FRAMES = 1200


def _frames_soundfile(path: str, n_fft: int) -> tuple[np.ndarray, int, int | None, int]:
    """Evenly spaced frames as int32 (keeps the original bits), plus sample rate and bits used."""
    import soundfile as sf
    with sf.SoundFile(path) as f:
        sr, n = f.samplerate, f.frames
        step = max(n_fft, (n - n_fft) // MAX_FRAMES)
        out = []
        for pos in range(0, max(1, n - n_fft), step):
            f.seek(pos)
            x = f.read(n_fft, dtype="int32", always_2d=True)
            if x.shape[0] == n_fft:
                out.append(x)
        subtype = f.subtype
    raw = np.stack(out) if out else np.zeros((0, n_fft, 1), np.int32)
    nz = raw[raw != 0]
    used = None
    if nz.size:
        low = int(np.bitwise_or.reduce((nz & -nz).astype(np.int64)))      # lowest set bit seen anywhere
        tz = (low & -low).bit_length() - 1
        used = 32 - tz
    return raw.astype(np.float64).mean(axis=2) / 2**31, sr, used, n


def _frames_any(path: str, n_fft: int) -> tuple[np.ndarray, int, None, int]:
    import essentia.standard as es
    audio, sr, nch, *_ = es.AudioLoader(filename=path)()
    x = np.asarray(audio, np.float64).mean(axis=1)
    n = x.size
    step = max(n_fft, (n - n_fft) // MAX_FRAMES)
    idx = np.arange(0, max(1, n - n_fft), step)
    fr = np.stack([x[i:i + n_fft] for i in idx if i + n_fft <= n]) if n >= n_fft else np.zeros((0, n_fft))
    return fr, int(sr), None, n


def _smooth(s: np.ndarray, bins: int) -> np.ndarray:
    k = np.ones(bins) / bins
    return np.convolve(np.pad(s, (bins // 2, bins - 1 - bins // 2), mode="edge"), k, mode="valid")


def spectrum_edge(frames: np.ndarray, sr: int) -> dict:
    """Upper edge of the spectrum: the steepest drop above 10 kHz and how much is above it."""
    n_fft = frames.shape[1]
    rms = np.sqrt(np.mean(frames ** 2, axis=1))
    loud = frames[rms > max(1e-4, np.percentile(rms, 30))] if rms.size else frames
    if loud.shape[0] < 20:
        return {"ok": False, "reason": "too little audio above silence"}
    win = np.hanning(n_fft)
    P = np.abs(np.fft.rfft(loud * win, axis=1)) ** 2
    db = 10 * np.log10(P + 1e-24)
    S = np.median(db, axis=0)                  # typical level per frequency on loud passages (robust to clipping bursts)
    freqs = np.fft.rfftfreq(n_fft, 1 / sr)
    hz = freqs[1]
    S = _smooth(S, max(3, int(round(120 / hz))))
    band = lambda lo, hi: float(np.mean(S[(freqs >= lo) & (freqs < hi)]))   # noqa: E731
    ref = band(1000, 6000)
    nyq = sr / 2
    top = min(nyq - 400, 30000)
    w0, w1 = int(round(150 / hz)), int(round(600 / hz))
    best_f, best_d = None, 0.0
    for i in np.where((freqs >= 10000) & (freqs <= top))[0]:
        if i - w1 < 0 or i + w1 >= S.size:
            continue
        d = float(np.mean(S[i - w1:i - w0]) - np.mean(S[i + w0:i + w1]))
        if d > best_d:
            best_f, best_d = float(freqs[i]), d
    # highest frequency still within 60 dB of the midrange
    alive = np.where((S > ref - 60) & (freqs >= 1000))[0]
    content_top = float(freqs[alive[-1]]) if alive.size else None
    hf = band(12000, 15000) - ref if nyq > 15500 else None
    above = None
    if best_f is not None and best_f + 400 < nyq:
        above = band(best_f + 300, min(best_f + 3000, nyq - 100)) - ref
    return {"ok": True, "cutoff_hz": round(best_f) if best_f else None, "cliff_db": round(best_d, 1),
            "above_db": round(above, 1) if above is not None else None, "hf_db": round(hf, 1) if hf is not None else None,
            "content_top_hz": round(content_top) if content_top else None, "frames": int(loud.shape[0])}


def _bitrate_class(fc: float) -> str:
    if fc < 15500:
        return "≤128 kbps"
    if fc < 17500:
        return "≈128–160 kbps"
    if fc < 19000:
        return "≈192–256 kbps"
    return "≈256–320 kbps"


def judge(fmt: str, sr: int, bits_declared: int | None, bits_used: int | None, e: dict, bitrate: int | None = None) -> dict:
    """Turn the measurements into a verdict with a confidence and a plain explanation."""
    fmt = (fmt or "").lower()
    lossless = fmt in LOSSLESS
    flags: list[str] = []
    if bits_declared and bits_used and bits_declared > 16 and bits_used <= 16:
        flags.append("padded_bits")
    if not e.get("ok"):
        return {"verdict": "inconclusive", "confidence": "low", "flags": flags, "note": e.get("reason", "not measured")}
    fc, cliff, hf, top = e["cutoff_hz"], e["cliff_db"], e["hf_db"], e["content_top_hz"]
    steep = cliff >= 25 and (e["above_db"] is None or e["above_db"] < -55)
    kfc = f"{fc / 1000:.1f} kHz" if fc else "?"

    if not lossless:
        kb = f"{round(bitrate / 1000)} kbps " if bitrate else ""
        note = f"Lossy file ({kb}{fmt.upper()})."
        verdict = "lossy"
        if steep and fc and bitrate and bitrate >= 256000 and fc < 17500:
            note += f" Its cutoff at {kfc} is typical of {_bitrate_class(fc)}: probably re-encoded from a lower bitrate."
            flags.append("reencoded")
        elif steep and fc:
            note += f" Cutoff at {kfc}."
        return {"verdict": verdict, "confidence": "high", "flags": flags, "note": note}

    if sr >= 88200 and top and top < 26000:
        flags.append("upsampled")

    if steep and fc and fc < 19500 and (hf is None or hf > -75 or fc < 15500):
        conf = "high" if (fc < 17500 or cliff >= 35) else "medium"
        v = {"verdict": "lossy_source", "confidence": conf, "flags": flags,
             "note": f"Everything above {kfc} is cut off by a {cliff:.0f} dB cliff, the mark of a lossy encode "
                     f"({_bitrate_class(fc)} MP3/AAC) converted to {fmt.upper()}."}
    elif steep and fc and fc < 20700:
        v = {"verdict": "suspect", "confidence": "low", "flags": flags,
             "note": f"Steep cutoff at {kfc}: typical of a 256–320 kbps MP3 or AAC, but some masters are filtered "
                     "there too. Can't be told apart from the spectrum alone; listen or check the source."}
    elif hf is not None and hf < -55 and not steep:
        v = {"verdict": "inconclusive", "confidence": "low", "flags": flags,
             "note": "Very little high-frequency content, so a lossy cutoff would not show. Can't judge."}
    else:
        v = {"verdict": "genuine", "confidence": "medium", "flags": flags,
             "note": f"No sign of a lossy source: content reaches {top / 1000:.1f} kHz without a cliff." if top else
                     "No sign of a lossy source."}
    if "upsampled" in flags:
        v["note"] += f" The file is {sr / 1000:g} kHz but nothing is above {top / 1000:.1f} kHz: upsampled from 44.1/48 kHz audio."
        if v["verdict"] == "genuine":
            v["verdict"], v["confidence"] = "upsampled", "high"
    if "padded_bits" in flags:
        v["note"] += f" Declared {bits_declared}-bit but the samples only use {bits_used} bits: padded 16-bit audio."
        if v["verdict"] == "genuine":
            v["verdict"] = "padded"
    return v


def analyze(path: str, fmt: str | None = None, bits_declared: int | None = None, bitrate: int | None = None) -> dict:
    t0 = time.time()
    fmt = (fmt or Path(path).suffix.lstrip(".")).lower()
    try:
        import soundfile as sf
        sr = sf.info(path).samplerate
        n_fft = 4096 if sr <= 50000 else 8192
        frames, sr, used, n = _frames_soundfile(path, n_fft)
    except Exception:
        frames, sr, used, n = _frames_any(path, 4096)
    e = spectrum_edge(frames, sr)
    v = judge(fmt, sr, bits_declared, used, e, bitrate)
    return {**v, **{k: e.get(k) for k in ("cutoff_hz", "cliff_db", "above_db", "hf_db", "content_top_hz")},
            "sample_rate": sr, "bits_used": used, "seconds": round(time.time() - t0, 2)}
