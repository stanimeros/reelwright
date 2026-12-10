#!/usr/bin/env python3
"""
contact_sheet.py — LOOK at a video without playing it: one image with labeled
thumbnails, so you can scan it and pick in/out points, spot the good moment,
check framing, or verify a render.

  tools/video/contact_sheet.py <video> [--interval 2 | --count 12] [--scenes]
      [--at 1.5,3.2,7] [--from 10 --to 20] [--cols 6] [--width 240] [--out sheet.jpg]

Which frames
  --interval S   one every S seconds (default: 12 frames spread evenly)
  --count N      N frames spread evenly over the range
  --scenes       + one frame right after every scene change (picture jump:
                 hard cut, whip pan, new subject) — marked "scene" in yellow
  --at T,T,...   exactly these times (overrides the spacing options)
  --from/--to    only look inside this range (s)

Output: <video stem>_sheet.jpg next to the video unless --out; prints the
times and (with --scenes) the scene-change list. Works on raw iPhone HEVC/HDR
(colors look flat — fine for judging content).
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _venv  # noqa: E402,F401
import cv2  # noqa: E402
import numpy as np  # noqa: E402

import _frames as F  # noqa: E402


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("video", type=Path)
    g = p.add_mutually_exclusive_group()
    g.add_argument("--interval", type=float, help="seconds between thumbnails")
    g.add_argument("--count", type=int, help="number of evenly spaced thumbnails")
    p.add_argument("--scenes", action="store_true", help="add a frame after each scene change")
    p.add_argument("--at", help="comma-separated times (s)")
    p.add_argument("--from", dest="t_from", type=float, default=0.0)
    p.add_argument("--to", dest="t_to", type=float)
    p.add_argument("--cols", type=int, default=6)
    p.add_argument("--width", type=int, default=240, help="thumbnail width (px)")
    p.add_argument("--out", type=Path)
    a = p.parse_args()

    if not a.video.exists():
        sys.exit(f"error: {a.video} not found")
    dur = F.probe(a.video)["dur"]
    t0, t1 = max(0.0, a.t_from), min(dur, a.t_to if a.t_to is not None else dur)
    if t1 <= t0:
        sys.exit(f"error: empty range {t0}–{t1} (video is {dur:.2f}s)")

    scenes = []
    if a.at:
        times = [float(x) for x in a.at.split(",") if x.strip()]
    else:
        if a.interval:
            times = list(np.arange(t0, t1, a.interval))
        else:
            n = a.count or 12
            times = [t0 + (t1 - t0) * (i + 0.5) / n for i in range(n)]
        if a.scenes:
            scenes = [t for t in F.scene_changes(a.video) if t0 <= t <= t1]
            marks = [min(t + 0.2, t1 - 0.04) for t in scenes]
            times = [t for t in times if all(abs(t - m) > 0.3 for m in marks)] + marks
    times = sorted({round(t, 2) for t in times if 0 <= t < dur})
    if not times:
        sys.exit("error: no frame times in range")

    tiles = []
    for t in times:
        img = F.grab(a.video, t, a.width)
        if img is None:
            continue
        is_scene = any(abs(t - (s + 0.2)) < 0.05 for s in scenes)
        tiles.append(F.labeled(img, bottom=f"{t:.2f}s" + ("  scene" if is_scene else ""),
                               color=F.YELLOW if is_scene else F.WHITE))
    if not tiles:
        sys.exit("error: no frames extracted")
    out = a.out or a.video.with_name(f"{a.video.stem}_sheet.jpg")
    out.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out), F.grid(tiles, a.cols), [cv2.IMWRITE_JPEG_QUALITY, 85])
    print(f"✓ {len(tiles)} frame(s) → {out}")
    print("  times: " + ", ".join(f"{t:.2f}" for t in times))
    if a.scenes:
        print("  scene changes: " + (", ".join(f"{t:.2f}" for t in scenes) or "none"))


if __name__ == "__main__":
    main()
