#!/usr/bin/env python3
"""
music_beats.py — LISTEN to a music track for editing: tempo, beat grid, bars,
and where the energy jumps (the drop / chorus), so montage cuts and animation
hits can land on the music.

  tools/video/music_beats.py <audio> [--from 30 --to 60] [--bpm 90-160]
      [--fps 30] [--json beats.json] [--plot beats.png]

Output (stdout JSON, or --json):
  {bpm, offset, beats: [s], downbeats: [s] (every 4th beat, phase picked by
   strength), beat_frames: [frame @ --fps], sections: [{start, end, energy}],
   drops: [s] (≤ 5 biggest energy jumps, next 2 bars ≥ 4 dB over the previous 2 — the best place for the
   hook / first hard cut), loudest: {start, end} (most energetic 15 s window —
   a good start offset for a short reel)}
Times are relative to --from (so they map straight onto a composition that
starts the track at that offset). --plot draws the envelope + beats to check.

How: spectral-flux onset envelope (10 ms hop) → tempo from its
autocorrelation (weighted toward 120 BPM to avoid half/double tempo) →
dynamic-programming beat tracker (Ellis 2007). No librosa needed.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _venv  # noqa: E402,F401
import numpy as np  # noqa: E402

import _audio as A  # noqa: E402

SR = 22050
HOP = 220   # ≈10 ms
NFFT = 2048


def onset_envelope(y):
    """(onset strength per 10 ms frame, RMS dB per frame) — STFT in blocks to keep memory flat."""
    n = 1 + (len(y) - NFFT) // HOP
    if n < 10:
        sys.exit("error: audio too short")
    win = np.hanning(NFFT).astype(np.float32)
    edges = None
    logb, rms = [], []
    for s0 in range(0, n, 1000):
        k = np.arange(s0, min(n, s0 + 1000))
        idx = np.arange(NFFT)[None, :] + HOP * k[:, None]
        mag = np.abs(np.fft.rfft(y[idx] * win, axis=1)).astype(np.float32)
        if edges is None:  # coarse log-spaced bands ("mel-ish")
            edges = np.unique(np.geomspace(2, mag.shape[1] - 1, 64).astype(int))
        bands = np.stack([mag[:, a:b].mean(axis=1) for a, b in zip(edges[:-1], edges[1:])], axis=1)
        logb.append(np.log1p(100 * bands))
        rms.append(20 * np.log10(np.sqrt((mag ** 2).mean(axis=1)) + 1e-9))
    logb = np.concatenate(logb)
    flux = np.concatenate([[0], np.maximum(0, np.diff(logb, axis=0)).sum(axis=1)])
    flux -= np.convolve(flux, np.ones(50) / 50, mode="same")  # remove slow trend
    flux = np.maximum(flux, 0)
    return flux / (flux.std() + 1e-9), np.concatenate(rms)


def tempo(env, fps, lo, hi):
    ac = np.correlate(env, env, mode="full")[len(env) - 1:]
    lags = np.arange(len(ac))
    bpm = 60 * fps / np.maximum(lags, 1)
    ok = (bpm >= lo) & (bpm <= hi)
    weight = np.exp(-0.5 * (np.log2(bpm / 120) / 0.9) ** 2)  # prior around 120 BPM
    score = np.where(ok, ac * weight, 0)
    lag = int(np.argmax(score))
    # parabolic refinement
    if 1 <= lag < len(ac) - 1:
        a, b, c = ac[lag - 1], ac[lag], ac[lag + 1]
        lag = lag + 0.5 * (a - c) / (a - 2 * b + c + 1e-9)
    return 60 * fps / lag


def track_beats(env, period, tightness=100):
    """Ellis DP: maximize onset strength at beats + penalty for period drift."""
    n = len(env)
    score = env.copy()
    back = np.full(n, -1)
    lo, hi = int(round(period / 2)), int(round(period * 2))
    tmpl = np.arange(-hi, -lo + 1)
    pen = -tightness * np.log(-tmpl / period) ** 2
    for i in range(hi, n):
        cand = score[i + tmpl] + pen
        k = int(np.argmax(cand))
        score[i] = env[i] + cand[k]
        back[i] = i + tmpl[k]
    # start from the best score in the last period
    i = int(np.argmax(score[-int(period):])) + n - int(period)
    beats = []
    while i >= 0:
        beats.append(i)
        i = back[i]
    return np.array(beats[::-1])


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("audio", type=Path)
    p.add_argument("--from", dest="t_from", type=float, default=0.0)
    p.add_argument("--to", dest="t_to", type=float)
    p.add_argument("--bpm", default="70-180", help="tempo search range, e.g. 90-160")
    p.add_argument("--fps", type=int, default=30)
    p.add_argument("--json", type=Path)
    p.add_argument("--plot", type=Path, help="PNG of envelope + beats + sections")
    a = p.parse_args()

    y = A.load_audio(a.audio, sr=SR)
    i0 = int(a.t_from * SR)
    i1 = int(a.t_to * SR) if a.t_to else len(y)
    y = y[i0:i1]
    if len(y) < SR * 2:
        sys.exit("error: need at least 2 s of audio")
    fps_env = SR / HOP
    env, rms_db = onset_envelope(y)
    lo, hi = (float(x) for x in a.bpm.split("-"))
    bpm = tempo(env, fps_env, lo, hi)
    period = fps_env * 60 / bpm
    bi = track_beats(env, period)
    beats = bi / fps_env

    # downbeat phase: the one of 4 phases whose beats carry the most onset energy
    strength = [env[bi[ph::4]].sum() for ph in range(4)]
    ph = int(np.argmax(strength))
    downbeats = beats[ph::4]

    # sections: RMS energy per bar (4 beats) in dB, merged when within 2.5 dB
    bars = list(downbeats) + [len(env) / fps_env]
    sections = []
    for s, e in zip(bars[:-1], bars[1:]):
        v = float(rms_db[int(s * fps_env):max(int(s * fps_env) + 1, int(e * fps_env))].mean())
        if sections and abs(v - sections[-1]["energy"]) < 2.5:
            sec = sections[-1]
            n = sec.setdefault("_n", 1)
            sec["energy"] = (sec["energy"] * n + v) / (n + 1)
            sec["_n"] = n + 1
            sec["end"] = e
        else:
            sections.append({"start": float(s), "end": float(e), "energy": v})
    # drops: bar where the next 2 bars are ≥ 4 dB louder than the previous 2,
    # strongest first, at most one per 8 bars, top 5
    bar_e = [float(rms_db[int(s * fps_env):max(int(s * fps_env) + 1, int(e * fps_env))].mean())
             for s, e in zip(bars[:-1], bars[1:])]
    jumps = []
    for i in range(2, len(bar_e) - 1):
        j = np.mean(bar_e[i:i + 2]) - np.mean(bar_e[i - 2:i])
        if j >= 4:
            jumps.append((j, i))
    picked = []
    for j, i in sorted(jumps, reverse=True):
        if all(abs(i - k) >= 8 for _, k in picked):
            picked.append((j, i))
    drops = sorted(round(float(bars[i]), 2) for _, i in picked[:5])
    for s in sections:
        s.pop("_n", None)
        s.update(start=round(s["start"], 2), end=round(s["end"], 2), energy=round(s["energy"], 1))

    win = int(15 * fps_env)
    if len(rms_db) > win:
        cs = np.convolve(rms_db, np.ones(win) / win, mode="valid")
        k = int(np.argmax(cs))
        loudest = {"start": round(k / fps_env, 2), "end": round((k + win) / fps_env, 2)}
    else:
        loudest = {"start": 0.0, "end": round(len(rms_db) / fps_env, 2)}

    res = {
        "bpm": round(float(bpm), 1),
        "offset": a.t_from,
        "beats": [round(float(t), 3) for t in beats],
        "downbeats": [round(float(t), 3) for t in downbeats],
        "beat_frames": [int(round(t * a.fps)) for t in beats],
        "sections": sections,
        "drops": drops,
        "loudest": loudest,
    }
    txt = json.dumps(res, indent=1)
    if a.json:
        a.json.write_text(txt, encoding="utf-8")
    else:
        print(txt)
    print(f"✓ {res['bpm']} BPM, {len(beats)} beats, {len(downbeats)} bars, drops at {drops or 'none'}, "
          f"loudest 15 s: {loudest['start']}–{loudest['end']} s", file=sys.stderr)

    if a.plot:
        import cv2
        W, H = 1600, 260
        img = np.full((H, W, 3), 24, np.uint8)
        t_end = len(env) / fps_env
        X = lambda t: int(t / t_end * (W - 1))  # noqa: E731
        lo_db, hi_db = np.percentile(rms_db, 2), rms_db.max()
        for x in range(W):
            i = int(x / (W - 1) * (len(rms_db) - 1))
            h = int(np.clip((rms_db[i] - lo_db) / (hi_db - lo_db + 1e-9), 0, 1) * (H - 40))
            img[H - 20 - h:H - 20, x] = (90, 90, 90)
        for t in beats:
            img[H - 20:H - 12, X(t)] = (200, 200, 200)
        for t in downbeats:
            img[20:H - 12, X(t)] = (0, 140, 200)
        for t in drops:
            img[:, max(0, X(t) - 1):X(t) + 2] = (60, 60, 230)
        cv2.imwrite(str(a.plot), img)
        print(f"  plot → {a.plot}", file=sys.stderr)


if __name__ == "__main__":
    main()
