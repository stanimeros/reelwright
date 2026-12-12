#!/usr/bin/env python3
"""
render.py — render a composition to mp4 (H.264, yuv420p). Only run when the
user asks for a render (they preview in Remotion Studio first).

  tools/video/render.py --comp <composition-id> [options]

Output: one folder per reel, out/<client>/reel/<name>/ for "<client>-reel-<name>"
ids (else out/<id>/); it also collects the .check.jpg sheets, caption.txt and
published.json (ig_publish.py).

Options:
  --both          the standard export (music model: music only fills the silence):
                    <name>.mp4         no music (props {"noMusic": true}) — Instagram
                                       (ig_publish.py attaches Instagram's track, ≤ 8)
                    <name>_tiktok.mp4  + a CC0 bed baked in by add_music.py, --music-under
                                       22 LU under the voice ≈ Instagram's level 8 — TikTok
  --music <track> the CC0 bed (public/library/music/<file>; "default" = the client's
                  track in public/library/music/defaults.json):
                    with --both  the bed of <name>_tiktok.mp4 (default track if omitted)
                    alone        an ad: the bed is baked into <name>.mp4 itself
                                 (Meta ads have no in-app music), 18 LU under the voice
                  --music-start 0|drop|<s> (default drop), --music-under (22 with --both, else 18)
                  Music is never part of a composition (except a montage's song) —
                  it is added here, after the render.
  --out <path>    instead of the default path (relative = repo root)
  --preview       half resolution, CRF 32 → <name>_preview.mp4
  --scale <f>     render at f × the composition size, e.g. 0.3333 → 360×640 drafts for a client
                  (unlike --preview: keeps --music, loudness and the check) → <name>_<h>p.mp4
  --props <json>  input props (merged with noMusic when a bed is added)
  --crf <n>       default 16
  --no-loudnorm   skip the post-render two-pass loudness normalization to
                  -14 LUFS / -1.5 dBTP (social target; on by default except --preview;
                  skipped by itself when the render has no audio stream)
  --platform <p>  ig|tiktok|meta|all — UI zones for the export check (default all)
  --no-check      skip check_export.py (runs after every render: text in the
                  apps' UI zones, loudness/peaks/silence, black/frozen frames —
                  read its WARN lines and the <name>.check.jpg sheet)
  --dry-run       print the npx command only
"""
import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _venv  # noqa: E402,F401
from _paths import ROOT  # noqa: E402
from normalize_audio import normalize  # noqa: E402

_SPECIAL = set(' !"$&\'()*,;<>?[\\]^`{|}')


def bash_q(s):
    """Quote like bash 3.2's printf %q (printable text), so --dry-run output is shell-pasteable."""
    if s == "":
        return "''"
    out = "".join("\\" + c if c in _SPECIAL else c for c in s)
    return "\\" + out if out.startswith("#") else out


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--comp", required=True, help="composition id")
    p.add_argument("--out")
    p.add_argument("--preview", action="store_true")
    p.add_argument("--scale", type=float, help="output size factor (0.3333 = 360×640 for a 1080×1920 reel)")
    p.add_argument("--both", action="store_true", help="<name>.mp4 (no music) + <name>_tiktok.mp4 (CC0 bed)")
    p.add_argument("--music", help='CC0 library track, or "default" (the client\'s); alone = baked into <name>.mp4 (ads)')
    p.add_argument("--music-start", default="drop")
    p.add_argument("--music-under", help="LU under the voice (default 22 with --both, else 18)")
    p.add_argument("--props", default="")
    p.add_argument("--crf", default="16")
    p.add_argument("--no-loudnorm", action="store_true")
    p.add_argument("--platform", default="all", choices=["ig", "tiktok", "meta", "all"])
    p.add_argument("--no-check", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    a = p.parse_args()
    sys.stdout.reconfigure(line_buffering=True)  # keep our lines in order with npx/ffmpeg output
    if a.both and not a.music:
        a.music = "default"
    if a.music_under is None:
        a.music_under = "22" if a.both else "18"
    if a.music and a.preview:
        p.error("--both / --music need a full render (not --preview)")

    os.chdir(ROOT)
    comp = a.comp
    m = re.match(r"^([a-z0-9]+)-reel-(.+)$", comp)
    out = a.out or (f"out/{m.group(1)}/reel/{m.group(2)}/{m.group(2)}.mp4" if m else f"out/{comp}/{comp}.mp4")
    if a.preview and not a.out:
        out = out.removesuffix(".mp4") + "_preview.mp4"
    if a.scale and not a.out:
        out = out.removesuffix(".mp4") + f"_{round(1080 * a.scale)}p.mp4"

    props = a.props
    if a.music:  # the bed comes from add_music.py, never from the composition
        try:
            d = json.loads(props or "{}")
        except json.JSONDecodeError as e:
            p.error(f"--props is not valid JSON ({e})")
        d["noMusic"] = True
        props = json.dumps(d)

    cmd = ["npx", "remotion", "render", "src/index.jsx", comp, out, "--codec", "h264", "--pixel-format", "yuv420p", "--gl=angle"]
    cmd += ["--crf", "32", "--scale=0.5", "--jpeg-quality=60"] if a.preview else ["--crf", a.crf]
    # Remotion needs whole-pixel sizes (1920 × 0.3333 is not): render at an exact scale at or above the target
    # (½ for small drafts), then shrink to the target with ffmpeg below
    exact = a.scale and all(abs(d * a.scale - round(d * a.scale)) < 1e-6 for d in (1080, 1920))
    if a.scale:
        cmd += [f"--scale={a.scale if exact else (0.5 if a.scale < 0.5 else 1)}"]
    if props:
        cmd += ["--props", props]

    if a.dry_run:
        print(" ".join(bash_q(c) for c in cmd) + " ")
        return
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    r = subprocess.run(cmd)
    if r.returncode != 0:
        sys.exit(r.returncode)
    print(f"✓ Rendered → {out}")
    if a.scale and not exact:
        w, h = round(1080 * a.scale / 2) * 2, round(1920 * a.scale / 2) * 2
        tmp = out.removesuffix(".mp4") + ".scale.tmp.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", out, "-vf", f"scale={w}:{h}:flags=lanczos", "-c:v", "libx264", "-crf", a.crf,
                        "-pix_fmt", "yuv420p", "-c:a", "copy", "-movflags", "+faststart", tmp], check=True)
        os.replace(tmp, out)
        print(f"✓ Scaled to {w}×{h}")

    if not a.no_loudnorm and not a.preview:
        has_audio = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index",
                                    "-of", "csv=p=0", out], capture_output=True, text=True).stdout.strip()
        if has_audio:
            normalize(out, lufs=-14, tp=-1.5, backup=False)
        else:  # a silent reel (all volume 0, music added in the app): nothing to normalize
            print("✓ No audio stream (silent reel) — loudness normalization skipped")

    if not a.no_check:
        subprocess.run([sys.executable, str(Path(__file__).resolve().parent / "check_export.py"), out, "--platform", a.platform])

    if a.music:
        track = a.music
        if track == "default":
            d = json.loads((ROOT / "public/library/music/defaults.json").read_text(encoding="utf-8"))
            track = d.get(m.group(1) if m else "", d["*"])
        bed_out = out.removesuffix(".mp4") + ("_tiktok.mp4" if a.both else ".music.tmp.mp4")
        r = subprocess.run([sys.executable, str(Path(__file__).resolve().parent / "add_music.py"), out, "--track", track,
                            "--start", a.music_start, "--under", a.music_under, "--out", bed_out])
        if r.returncode != 0:
            sys.exit(r.returncode)
        if not a.both:  # ad: the bed replaces the dry render
            os.replace(bed_out, out)
            print(f"✓ {out} (with the bed)")


if __name__ == "__main__":
    main()
