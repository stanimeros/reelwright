#!/usr/bin/env python3
"""
make_sfx.py — GENERATE the library's synthesized sound effects from code, so
every one of them has a provable source (CC0, no samples, no recordings).

  tools/video/make_sfx.py [--out public/library/sounds] [--only ding,tick] [--list]

Writes public/library/sounds/gen-<name>.mp3 (re-running is safe, same seed =
same files), then run tools/video/sfx_levels.py so kit <Sfx db> knows their
loudness. Each file is padded to ≥ 0.8 s of tail silence, otherwise ffmpeg's
400 ms loudness window can't measure a 50 ms blip.

The sounds (pick them by MEANING — the kit catalogue src/kit/sounds.js maps
meanings to files; use <Sfx src="ding">):
  ding, success, fanfare     correct / done / a win
  buzzer, alert, undo        wrong / warning / a mistake
  tick                       countdown, deadline, a number ticking
  swoop_up                   something going up (growth, level up)
  pop, thock                 small soft accent under a word
  swish                      soft transition (NOT a hook whoosh)
  thud, subdrop              weight on a big statement or a number
  shimmer                    something new, "look at this"
  rise                       build before a reveal (starts ~1.4 s before the word)

Synthesis ported from artemisln/edit-reel scripts/make-sfx.py (MIT; its
generated sounds are CC0): a quick attack and an exponential fade per note,
plus low-passed noise for the swish/rise.
"""
import argparse
import math
import random
import shutil
import struct
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import ROOT  # noqa: E402

RATE = 44100
MIN_LEN = 0.8  # s — sfx_levels.py needs ≥ one 400 ms window + margin


def _wave(kind, phase):
    x = phase % 1.0
    if kind == "sine":
        return math.sin(2 * math.pi * x)
    if kind == "square":
        return 1.0 if x < 0.5 else -1.0
    if kind == "sawtooth":
        return 2.0 * x - 1.0
    return 4.0 * abs(x - 0.5) - 1.0  # triangle


def _grow(buf, need):
    if len(buf) < need:
        buf.extend([0.0] * (need - len(buf)))


def tone(buf, freq, dur, kind="triangle", vol=0.16, at=0.0, freq_end=None, decay=5.5):
    """One note: 12 ms attack, exponential decay; optional exponential pitch glide to freq_end."""
    start, n = int(at * RATE), int(dur * RATE)
    _grow(buf, start + n + 1)
    phase, attack = 0.0, max(1, int(0.012 * RATE))
    for k in range(n):
        t = k / n
        f = freq if freq_end is None else freq * (freq_end / freq) ** t
        phase += f / RATE
        env = (k / attack) if k < attack else math.exp(-decay * (k - attack) / max(1, n - attack))
        buf[start + k] += vol * env * _wave(kind, phase)


def noise(buf, dur, vol=0.2, at=0.0, rise=False, smooth_from=0.9, smooth_to=0.2, rng=None):
    """One-pole low-passed noise; smoothing goes smooth_from → smooth_to (lower = brighter)."""
    rng = rng or random
    start, n = int(at * RATE), int(dur * RATE)
    _grow(buf, start + n + 1)
    y = 0.0
    for k in range(n):
        t = k / n
        a = smooth_from + (smooth_to - smooth_from) * t
        y = a * y + (1 - a) * rng.uniform(-1, 1)
        env = t ** 2 if rise else math.sin(math.pi * t)
        buf[start + k] += vol * env * y * 3


def _recipes(rng):
    """name → (builder(buf), gain). Builders only add into the buffer."""
    def seq(freqs, step, **kw):
        return lambda b: [tone(b, f, at=i * step, **kw) for i, f in enumerate(freqs)]

    return {
        "ding": (lambda b: (tone(b, 880, 0.10), tone(b, 1320, 0.14, vol=0.12, at=0.06)), 1.6),
        "success": (seq([988, 1319, 1568, 1976], 0.06, dur=0.18, vol=0.14), 1.6),
        "fanfare": (seq([523, 659, 784, 1047, 784, 1047, 1319], 0.09, dur=0.22, vol=0.16), 1.6),
        "undo": (lambda b: tone(b, 420, 0.12, "sine", 0.10, freq_end=280), 1.6),
        "tick": (lambda b: tone(b, 950, 0.05, "square", 0.05), 1.0),
        "buzzer": (lambda b: (tone(b, 150, 0.8, "sawtooth", 0.14), tone(b, 157, 0.8, "sawtooth", 0.10)), 1.2),
        "swoop_up": (lambda b: tone(b, 300, 0.24, "sine", 0.12, freq_end=900), 1.6),
        "alert": (lambda b: (tone(b, 700, 0.10, "square", 0.07), tone(b, 1050, 0.18, "square", 0.07, at=0.09)), 1.0),
        # soft pack: quiet accents that sit under a voice
        "pop": (lambda b: tone(b, 900, 0.07, "sine", 0.2, freq_end=500, decay=7), 1.6),
        "swish": (lambda b: noise(b, 0.35, 0.25, smooth_from=0.95, smooth_to=0.55, rng=rng), 1.6),
        "thock": (lambda b: (tone(b, 220, 0.09, "sine", 0.25, freq_end=140, decay=8), noise(b, 0.02, 0.1, rng=rng)), 1.6),
        "thud": (lambda b: tone(b, 90, 0.35, "sine", 0.35, freq_end=50, decay=6), 1.6),
        "subdrop": (lambda b: tone(b, 120, 0.9, "sine", 0.35, freq_end=38, decay=3), 1.6),
        "shimmer": (seq([2093, 2637, 3136, 3951, 3136], 0.05, dur=0.35, kind="sine", vol=0.05, decay=4), 1.6),
        "rise": (lambda b: (noise(b, 1.4, 0.18, rise=True, smooth_from=0.97, smooth_to=0.3, rng=rng),
                            tone(b, 200, 1.4, "sine", 0.06, freq_end=800, decay=0.5)), 1.6),
    }


def _save(path, buf, gain):
    _grow(buf, int(MIN_LEN * RATE))
    peak = max(1e-9, max(abs(v) for v in buf))
    scale = min(gain, 0.9 / peak)
    frames = b"".join(struct.pack("<h", int(max(-1.0, min(1.0, v * scale)) * 32767)) for v in buf)
    with tempfile.TemporaryDirectory() as tmp:
        wav = Path(tmp) / "s.wav"
        with wave.open(str(wav), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(RATE)
            w.writeframes(frames)
        subprocess.run(["ffmpeg", "-nostdin", "-y", "-loglevel", "error", "-i", str(wav),
                        "-codec:a", "libmp3lame", "-q:a", "3", str(path)], check=True)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", type=Path, default=ROOT / "public/library/sounds")
    p.add_argument("--only", help="comma-separated names (default: all)")
    p.add_argument("--list", action="store_true", help="print the names and exit")
    a = p.parse_args()
    if not shutil.which("ffmpeg"):
        sys.exit("error: ffmpeg not on PATH")
    recipes = _recipes(None)
    if a.list:
        print("\n".join(recipes))
        return
    names = a.only.split(",") if a.only else list(recipes)
    unknown = [n for n in names if n not in recipes]
    if unknown:
        sys.exit(f"error: unknown sound(s) {unknown}; known: {', '.join(recipes)}")
    a.out.mkdir(parents=True, exist_ok=True)
    for name in names:
        build, gain = _recipes(random.Random(f"sfx-{name}"))[name]  # per-sound seed: same file every run
        buf = []
        build(buf)
        dest = a.out / f"gen-{name.replace('_', '-')}.mp3"
        _save(dest, buf, gain)
        print(f"  {dest.relative_to(ROOT) if dest.is_relative_to(ROOT) else dest}")
    print(f"✓ {len(names)} sounds → {a.out}\n  next: tools/video/sfx_levels.py  (measure them for <Sfx db>)")


if __name__ == "__main__":
    main()
