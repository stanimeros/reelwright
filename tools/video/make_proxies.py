#!/usr/bin/env python3
"""make_proxies.py — light copies of prepped footage, for the Studio preview only.

  tools/video/make_proxies.py <media dir or file> [...] [--width 540] [--force]

Writes <dir>/_preview/<name>.mp4: same length, same frame rate, 540 px wide (a quarter of the pixels to decode, grade and
draw), keyframe every 0.5 s, moov up front, sound kept. The kit (media.jsx previewSrc) plays a copy in Studio when it exists
and is newer than its original; renders and stills always read the original. Idempotent: only missing or outdated copies are made.
"""
import _venv  # noqa: F401
import _heavy
import argparse, subprocess, sys
from pathlib import Path

VIDEO = {".mov", ".mp4", ".m4v", ".webm"}


def proxy_of(f):
    return f.parent / "_preview" / (f.stem + ".mp4")


def stale(f):
    p = proxy_of(f)
    return not p.exists() or p.stat().st_mtime < f.stat().st_mtime


def make(f, width=540):
    out = proxy_of(f)
    out.parent.mkdir(exist_ok=True)
    q = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,r_frame_rate", "-of", "csv=p=0", str(f)], capture_output=True, text=True).stdout.strip().split(",")
    n, d = map(float, q[1].split("/"))
    tmp = out.with_suffix(".tmp.mp4")
    r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(f), "-map", "0:v:0", "-map", "0:a:0?", "-vf", f"scale={min(width, int(q[0]))}:-2", "-fps_mode", "passthrough",
                        "-c:v", "h264_videotoolbox", "-q:v", "55", "-a53cc", "0", "-pix_fmt", "yuv420p", "-g", str(max(1, round(n / d / 2))), "-bf", "0",
                        "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(tmp)], capture_output=True, text=True)
    if r.returncode:
        tmp.unlink(missing_ok=True)
        print(f"✗ {f.name}: {r.stderr.strip()[:200]}")
        return False
    tmp.replace(out)
    print(f"✓ {out}  {f.stat().st_size >> 20} → {out.stat().st_size >> 20} MB")
    return True


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("paths", nargs="+", type=Path)
    ap.add_argument("--width", type=int, default=540)
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    files = [f for p in a.paths for f in (sorted(p.iterdir()) if p.is_dir() else [p]) if f.suffix.lower() in VIDEO]
    todo = [f for f in files if a.force or stale(f)]
    if todo:
        _heavy.heavy()
    ok = all([make(f, a.width) for f in todo])
    print(f"{'✓' if ok else '✗'} {len(todo)} made, {len(files) - len(todo)} up to date")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
