#!/usr/bin/env python3
"""
render_frames.py — render still frames for a layout check (hook text,
subtitles, overlays vs. the face). Only renders — whoever runs it must open
the stills and fix offsets in the JSX if anything overlaps.

  tools/video/render_frames.py --comp <composition-id> --out <dir> <frame> [frame ...]
      any registered composition, e.g. --comp stanimeros-reel-20261017a --out /tmp/f 15 90 300
  --sheet     also write <dir>/sheet.jpg: every frame side by side (360 px
              wide, labeled with its frame number) — one image to read
              instead of N full-size PNGs
  --dry-run   print the npx commands only

Relative --out paths are relative to the repo root.

Output: <dir>/frame_<N>.png per frame (+ sheet.jpg with --sheet).
"""
import argparse
import shlex
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _venv  # noqa: E402,F401
from _paths import ROOT  # noqa: E402


def still(comp, out, frame, dry):
    cmd = ["npx", "remotion", "still", "src/index.jsx", comp, str(out), f"--frame={frame}", "--log=error", "--gl=angle"]
    if dry:
        print(shlex.join(cmd))
        return
    if subprocess.run(cmd, cwd=ROOT).returncode != 0:
        sys.exit(f"Error: still render failed (frame {frame})")
    print(f"  ✓ {out}")


def write_sheet(paths, out, cols=4, width=360):
    """Labeled grid of the rendered stills (via _frames.py)."""
    import cv2
    from _frames import grid, labeled
    tiles = []
    for path in paths:
        img = cv2.imread(str(path))
        if img is None:
            continue
        img = cv2.resize(img, (width, round(img.shape[0] * width / img.shape[1])))
        tiles.append(labeled(img, bottom=f"frame {path.stem.split('_')[-1]}"))
    if not tiles:
        sys.exit("Error: no stills to put on the sheet")
    cv2.imwrite(str(out), grid(tiles, cols), [cv2.IMWRITE_JPEG_QUALITY, 85])
    print(f"✓ sheet → {out}")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--comp", required=True, help="any registered composition id")
    p.add_argument("--out", type=Path, required=True, help="output dir (relative = repo root)")
    p.add_argument("--sheet", action="store_true", help="also write <dir>/sheet.jpg (all frames, labeled)")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("frames", nargs="*", type=int)
    a = p.parse_args()
    sys.stdout.reconfigure(line_buffering=True)  # keep our lines in order with npx output

    if not a.frames:
        p.error("give at least one frame number")
    out = ROOT / a.out  # relative = from the repo root (absolute paths pass through)
    if not a.dry_run:
        out.mkdir(parents=True, exist_ok=True)
    for f in a.frames:
        still(a.comp, out / f"frame_{f}.png", f, a.dry_run)
    if a.sheet and not a.dry_run:
        write_sheet([out / f"frame_{f}.png" for f in a.frames], out / "sheet.jpg")


if __name__ == "__main__":
    main()
