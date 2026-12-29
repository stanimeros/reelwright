#!/usr/bin/env python3
"""
make_variants.py — versions of one of your finished reels, for testing as
trial reels: a tighter frame, a slightly different light, speed, or a later
start (another first line as the hook). Works on the rendered mp4, no Remotion.

  tools/video/make_variants.py <reel.mp4>                     # all presets
  tools/video/make_variants.py <reel.mp4> --only fast,bright
  tools/video/make_variants.py <reel.mp4> --custom "hook2:start=2.4,speed=1.05"
  tools/video/make_variants.py <reel.mp4> --dry-run

Presets: fast (speed 1.06) · bright (+brightness, zoom 1.03) · close (zoom
1.06, speed 1.03) · warm (warmer, a touch more contrast, speed 1.04).
--custom "name:key=value,…" (repeatable; replaces the presets unless --only is
also given). Keys: zoom 1–1.08, speed 0.9–1.15, brightness -0.1–0.1,
contrast 0.9–1.15, saturation 0.8–1.25, warmth -0.1–0.1, start (seconds cut
from the beginning: pick it between two words, e.g. with find_pauses.py).

Zoom is a centred crop of the whole picture, baked text included, so it stays
small; look at the result (contact_sheet.py) and run check_export.py on it.
The voice keeps its pitch at any speed. Size and fps stay the source's.
Writes <folder>/variants/<name>_<variant>.mp4 and copies caption.txt there if
the reel has one. Existing variants are skipped unless --force.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _heavy  # noqa: E402

PRESETS = {
    "fast": {"speed": 1.06},
    "bright": {"brightness": 0.03, "zoom": 1.03},
    "close": {"zoom": 1.06, "speed": 1.03},
    "warm": {"warmth": 0.04, "contrast": 1.04, "speed": 1.04},
}
LIMITS = {"zoom": (1, 1.08), "speed": (0.9, 1.15), "brightness": (-0.1, 0.1), "contrast": (0.9, 1.15),
          "saturation": (0.8, 1.25), "warmth": (-0.1, 0.1), "start": (0, 600)}


def parse_custom(text):
    name, _, body = text.partition(":")
    if not name.replace("-", "").isalnum() or not body:
        sys.exit(f'Error: --custom {text!r}: expected "name:key=value,…" (name: letters, digits, -)')
    opts = {}
    for part in body.split(","):
        key, _, val = part.partition("=")
        key = key.strip()
        if key not in LIMITS:
            sys.exit(f"Error: unknown key {key!r} (use {', '.join(LIMITS)})")
        try:
            opts[key] = float(val)
        except ValueError:
            sys.exit(f"Error: {key}={val!r} is not a number")
        lo, hi = LIMITS[key]
        if not lo <= opts[key] <= hi:
            sys.exit(f"Error: {key}={val} is outside {lo}–{hi}")
    return name, opts


def probe(src):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                        "stream=codec_type,width,height,r_frame_rate:format=duration", "-of", "json", str(src)],
                       capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"Error: cannot read {src}: {r.stderr.strip()}")
    d = json.loads(r.stdout)
    v = next((s for s in d["streams"] if s["codec_type"] == "video"), None)
    if not v:
        sys.exit(f"Error: {src} has no video")
    return v["width"], v["height"], v["r_frame_rate"], any(s["codec_type"] == "audio" for s in d["streams"]), float(d["format"]["duration"])


def command(src, dst, o, info):
    w, h, fps, has_audio, _ = info
    speed, zoom = o.get("speed", 1), o.get("zoom", 1)
    vf = []
    if zoom > 1:
        vf += [f"scale={round(w * zoom / 2) * 2}:{round(h * zoom / 2) * 2}:flags=lanczos", f"crop={w}:{h}"]
    eq = [f"{k}={o[k]}" for k in ("brightness", "contrast", "saturation") if k in o]
    if eq:
        vf.append("eq=" + ":".join(eq))
    if o.get("warmth"):
        vf.append(f"colorbalance=rm={o['warmth']}:bm={-o['warmth']}")
    vf += [f"setpts=(PTS-STARTPTS)/{speed}", f"fps={fps}", "format=yuv420p"]
    cmd = ["ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y", "-ss", str(o.get("start", 0)), "-i", str(src),
           "-map", "0:v:0", "-vf", ",".join(vf), "-c:v", "libx264", "-crf", "17", "-preset", "medium"]
    if has_audio:
        cmd += ["-map", "0:a:0", "-af", f"asetpts=PTS-STARTPTS,atempo={speed}", "-c:a", "aac", "-b:a", "256k", "-ar", "48000"]
    return cmd + ["-movflags", "+faststart", str(dst)]


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("video", type=Path)
    p.add_argument("--only", help="comma-separated presets")
    p.add_argument("--custom", action="append", default=[], metavar="NAME:K=V,…")
    p.add_argument("--out", type=Path, help="default: variants/ next to the video")
    p.add_argument("--force", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    a = p.parse_args()
    src = a.video.resolve()
    if not src.exists():
        sys.exit(f"Error: {src} not found")
    names = [n.strip() for n in a.only.split(",")] if a.only else ([] if a.custom else list(PRESETS))
    if bad := [n for n in names if n not in PRESETS]:
        sys.exit(f"Error: unknown preset {', '.join(bad)} (have {', '.join(PRESETS)})")
    jobs = {n: PRESETS[n] for n in names} | dict(parse_custom(c) for c in a.custom)
    info = probe(src)
    for n, o in jobs.items():
        if o.get("start", 0) >= info[4] - 1:
            sys.exit(f"Error: {n}: start={o['start']} leaves nothing of a {info[4]:.1f} s video")
    out = a.out or src.parent / "variants"
    if not a.dry_run:
        _heavy.heavy()
        out.mkdir(parents=True, exist_ok=True)
        cap = src.parent / "caption.txt"
        if cap.exists() and not (out / "caption.txt").exists():
            shutil.copy(cap, out / "caption.txt")
    for n, o in jobs.items():
        dst = out / f"{src.stem}_{n}.mp4"
        length = (info[4] - o.get("start", 0)) / o.get("speed", 1)
        line = f"{dst.name}  {length:.1f} s  " + " ".join(f"{k}={v}" for k, v in o.items())
        if a.dry_run:
            print("would make " + line)
            continue
        if dst.exists() and not a.force:
            print(f"exists     {dst.name} (--force to redo)")
            continue
        tmp = dst.with_name(f".{dst.stem}.part.mp4")
        r = subprocess.run(command(src, tmp, o, info), capture_output=True, text=True)
        if r.returncode:
            tmp.unlink(missing_ok=True)
            sys.exit(f"Error: {n}: {r.stderr.strip()[-600:]}")
        os.replace(tmp, dst)
        print("✓ " + line)


if __name__ == "__main__":
    main()
