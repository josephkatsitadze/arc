"""Model stage: pretrained Essentia/MTG networks run on the track's audio (16 kHz mono).

Outputs are model *estimates*, not measurements, and are stored as such:
  * discogs-effnet embedding (1280-d, mean over ~1 s patches) -> sound-alike similarity
  * Discogs-400 style probabilities (top styles kept)
  * voice/instrumental per patch -> vocal presence timeline, vocal fraction, longest vocal run
  * mood heads (aggressive/sad/happy/relaxed/party), bright/dark timbre,
    tonal/atonal (stored, not used: it rates nearly all electronic music atonal), danceability, approachability, engagement, MTG-Jamendo mood/theme tags (56)
  * DEAM arousal/valence (musicnn embedding, 1-9 scale)
Nothing here is guessed: if a model fails the field is NULL and the error is recorded.
"""
from __future__ import annotations

import numpy as np

from . import models as M

ML_VERSION = "ml-1"
SR = 16000
CHUNK_S = 16  # stored sound-embedding resolution (for section-level similarity later)

_cache: dict = {}


def _algos():
    if _cache:
        return _cache
    import essentia
    import essentia.standard as es
    essentia.log.warningActive = False
    essentia.log.infoActive = False
    p = lambda stem: str(M.path(stem + ".pb"))  # noqa: E731
    _cache["effnet"] = es.TensorflowPredictEffnetDiscogs(graphFilename=p(M.EFFNET), output="PartitionedCall:1")
    _cache["musicnn"] = es.TensorflowPredictMusiCNN(graphFilename=p(M.MUSICNN), output="model/dense/BiasAdd")
    _cache["deam"] = es.TensorflowPredict2D(graphFilename=p(M.DEAM), output="model/Identity")
    heads = {}
    for name, stem in M.HEADS.items():
        meta = M.meta(stem)
        out = next(o["name"] for o in meta["schema"]["outputs"] if o.get("output_purpose") == "predictions")
        inp = meta["schema"]["inputs"][0]["name"]
        heads[name] = (es.TensorflowPredict2D(graphFilename=p(stem), input=inp, output=out), meta["classes"])
    _cache["heads"] = heads
    _cache["loader"] = es
    return _cache


def _prob(pred: np.ndarray, classes: list[str], cls: str) -> np.ndarray:
    return pred[:, classes.index(cls)]


def analyze(path: str) -> tuple[dict, dict]:
    """Return (scalars for the track_ml table, arrays for the npz)."""
    a = _algos()
    es = a["loader"]
    audio = es.MonoLoader(filename=path, sampleRate=SR, resampleQuality=4)()
    if len(audio) < SR * 10:
        raise ValueError("shorter than 10 s")
    emb = np.asarray(a["effnet"](audio), np.float32)  # (patches, 1280), ~1 s hop
    n = len(emb)
    hop_s = (len(audio) / SR) / max(n, 1)

    out: dict = {"ml_version": ML_VERSION, "patches": n}
    arrays: dict = {"patch_hop_s": np.float32(hop_s)}

    preds = {name: np.asarray(algo(emb)) for name, (algo, _) in a["heads"].items()}
    cls = {name: c for name, (_, c) in a["heads"].items()}

    # vocals over time
    voice = _prob(preds["voice"], cls["voice"], "voice")
    arrays["voice"] = voice.astype(np.float16)
    on = voice > 0.5
    runs, cur = [], 0
    for v in on:
        cur = cur + 1 if v else 0
        if cur:
            runs.append(cur)
    out["voice_mean"] = float(voice.mean())
    out["voice_fraction"] = float(on.mean())
    out["voice_longest_s"] = float(max(runs, default=0) * hop_s)
    female = _prob(preds["gender"], cls["gender"], "female")
    out["voice_female"] = float(female[on].mean()) if on.sum() >= 8 else None

    def mean(name, c):
        return float(_prob(preds[name], cls[name], c).mean())

    out["aggressive"] = mean("aggressive", "aggressive")
    out["sad"] = mean("sad", "sad")
    out["happy"] = mean("happy", "happy")
    out["relaxed"] = mean("relaxed", "relaxed")
    out["party"] = mean("party", "party")
    out["dark_timbre"] = mean("timbre", "dark")
    out["dark_nsynth"] = mean("bright_dark", "dark")
    out["tonal"] = mean("tonal", "tonal")
    out["danceability"] = mean("danceability", "danceable")
    out["approachability"] = float(preds["approachability"].mean())
    out["engagement"] = float(preds["engagement"].mean())

    mt = preds["moodtheme"].mean(axis=0)
    out["moodtheme"] = {c: round(float(v), 4) for c, v in zip(cls["moodtheme"], mt)}

    g = preds["genre"].mean(axis=0)
    order = np.argsort(g)[::-1][:8]
    out["styles"] = [[cls["genre"][i], round(float(g[i]), 4)] for i in order]
    arrays["genre"] = g.astype(np.float16)

    # arousal / valence (DEAM, 1-9)
    mn = np.asarray(a["musicnn"](audio))
    av = np.asarray(a["deam"](mn)).mean(axis=0)
    out["valence"], out["arousal"] = float(av[0]), float(av[1])

    # sound embedding: track mean + 16 s chunk means (float16)
    arrays["emb_mean"] = emb.mean(axis=0).astype(np.float32)
    per = max(1, int(round(CHUNK_S / hop_s)))
    chunks = [emb[i: i + per].mean(axis=0) for i in range(0, n, per)]
    arrays["emb_chunks"] = np.asarray(chunks, np.float16)
    return out, arrays
