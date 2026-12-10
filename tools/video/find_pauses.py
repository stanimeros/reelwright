#!/usr/bin/env python3
"""
find_pauses.py — list the pauses between speech in a media file as safe,
padded cut ranges (the dead air you could jump-cut without touching a word).

  tools/video/find_pauses.py <media> [--min 0.6] [--pad 0.08] [--min-cut 0.2] [--json out.json]

Each pause is measured from where the previous word has fully decayed to where
the next word's soft onset (σ/φ/θ...) begins — relative to the clip's own
noise floor, so it works at any recording level. The cut range is then shrunk
by --pad on both sides; ranges shorter than --min-cut are dropped.

Output: [{start, end, dur, pause_start, pause_end}, ...] (seconds; start/end
= padded cut range, pause_* = measured silence) on stdout or --json.

Why not silencedetect: an absolute -30 dB threshold on -20 LUFS audio starts
cuts 30-100 ms before the previous word has decayed.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _venv  # noqa: E402,F401
import json  # noqa: E402
import math  # noqa: E402

import _audio as A  # noqa: E402


def pauses(path, min_pause, pad, min_cut):
    db = A.file_envelope(path)
    return A.pause_cuts(db, A.Levels(db), min_pause, pad, min_cut)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("media")
    p.add_argument("--min", type=float, default=0.6, help="min measured pause (s)")
    p.add_argument("--pad", type=float, default=0.08, help="kept on each side of the cut (s)")
    p.add_argument("--min-cut", type=float, default=0.2, help="drop cut ranges shorter than this (s)")
    p.add_argument("--json", type=Path)
    a = p.parse_args()
    res = pauses(a.media, a.min, a.pad, a.min_cut)
    s = json.dumps(res, indent=1)
    if a.json:
        a.json.write_text(s, encoding="utf-8")
        print(f"✓ {len(res)} pause(s) ≥ {a.min}s → {a.json}", file=sys.stderr)
    else:
        print(s)


if __name__ == "__main__":
    main()
