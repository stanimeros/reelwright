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
  --entry     another entry file than src/index.jsx, e.g. a small file that registers only your composition: faster, and
              another reel's half-edited file can't break it (several agents working at once)

All frames share one bundle and one browser, so ask for them in one call.

Relative --out paths are relative to the repo root.

Output: <dir>/frame_<N>.png per frame (+ sheet.jpg with --sheet).
"""
import argparse
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _venv  # noqa: E402,F401
import _heavy  # noqa: E402
from _paths import ROOT  # noqa: E402


# One bundle and one browser for all frames (`npx remotion still` bundles the whole project again for every frame).
_NODE = r"""
const { createRequire } = require("module");
const fs = require("fs");
const [root, entry, id, props, ...jobs] = process.argv.slice(1);
const q = createRequire(root + "/package.json");
const { bundle } = q("@remotion/bundler");
const { selectComposition, renderStill, openBrowser } = q("@remotion/renderer");
(async () => {
  let serveUrl, browser, code = 0;
  try {
    serveUrl = await bundle({ entryPoint: entry, rootDir: root, publicDir: root + "/public", symlinkPublicDir: true });
    const chromiumOptions = { gl: "angle" };
    browser = await openBrowser("chrome", { chromiumOptions });
    const inputProps = JSON.parse(props);
    const composition = await selectComposition({ serveUrl, id, inputProps, puppeteerInstance: browser, chromiumOptions });
    for (const job of jobs) {
      const cut = job.indexOf(":");
      const output = job.slice(cut + 1);
      await renderStill({ composition, serveUrl, inputProps, frame: Number(job.slice(0, cut)), output, puppeteerInstance: browser,
        chromiumOptions, onBrowserLog: (l) => l.type === "error" && console.error("  browser: " + l.text.slice(0, 300)) });
      console.log("  ✓ " + output);
    }
  } catch (e) {
    console.error(e.stack || String(e));
    code = 1;
  }
  if (browser) await browser.close({ silent: true });
  if (serveUrl) fs.rmSync(serveUrl, { recursive: true, force: true }); // its public/ is a symlink: only the link goes
  process.exit(code);
})();
"""


def render_stills(comp, frames, out, entry):
    jobs = [f"{f}:{out / f'frame_{f}.png'}" for f in frames]
    if subprocess.run(["node", "-e", _NODE, "--", str(ROOT), str(ROOT / entry), comp, "{}", *jobs], cwd=ROOT).returncode != 0:
        sys.exit("Error: still render failed (see above)")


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
    p.add_argument("--entry", default="src/index.jsx", help="entry file that registers the composition (relative = repo root)")
    p.add_argument("frames", nargs="*", type=int)
    a = p.parse_args()
    _heavy.heavy()  # one heavy job at a time on this machine
    sys.stdout.reconfigure(line_buffering=True)  # keep our lines in order with npx output

    if not a.frames:
        p.error("give at least one frame number")
    out = ROOT / a.out  # relative = from the repo root (absolute paths pass through)
    out.mkdir(parents=True, exist_ok=True)
    render_stills(a.comp, a.frames, out, a.entry)
    if a.sheet:
        write_sheet([out / f"frame_{f}.png" for f in a.frames], out / "sheet.jpg")


if __name__ == "__main__":
    main()
