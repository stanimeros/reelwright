#!/usr/bin/env python3
"""
prep_media.py — prepare phone/camera footage for a hand-built reel so Studio
preview plays smoothly (see the remotion-smooth-playback skill).

  tools/video/prep_media.py [--keep-names] [--start N] [--fps source|N] [--force] <src_dir> <media_dir>
  tools/video/prep_media.py --normalize <media_dir> [--fps …]   # re-encode files already there
  tools/video/prep_media.py --keep-names --only <takes.js> <src_dir> <media_dir>   # only what the reel plays

Every video/photo in <src_dir> is written to <media_dir>:
  - names: NN_<original>.<ext>, NN = recording order (quicktime creationdate,
    else file birth time); --start N continues the numbering of an earlier
    batch. --keep-names keeps the original basename instead (e.g. takes
    already renamed "<CODE>_IMG_1234.MOV" by apply_takes.py → <CODE>_IMG_1234.mov)
  - iPhone HDR (HLG / Dolby Vision) → tone-mapped to SDR via avconvert
    Preset1920x1080 (PresetHighestQuality would keep DV clips HDR)
  - every video → H.264 1080 wide, keyframe every 0.5 s (GOP = fps / 2),
    +faststart, AAC 48 kHz. Short GOP + moov up front = cheap seeks at cuts.
  - frame rate: --fps source (default, user's rule: keep the original's fps) =
    the source's rate snapped to a whole number (59.94 → 60, 29.97 → 30), so
    a 60 fps iPhone clip stays 60 fps; --fps 30 forces 30. The composition must
    use the same rate: make_takes.py writes it into takes.js as FPS.
  - HEIC/JPG → JPEG, longest side 2560; PNG copied.
  - encoder: Apple hardware H.264 (h264_videotoolbox, ~2× libx264 medium, visually the same).
  - --only <takes.js> [--margin 1]: encode only what the reel plays — the takes' ranges ± margin get real
    picture, the rest of each file is black (same length, so takes.js source times stay valid), audio in
    full; files the reel doesn't use are skipped. Order: transcribe.py + make_takes.py on the RAW folder
    (--media raw --media-const <clip>/media) → prep_media.py --only takes.js → composition. A 10-min
    recording whose reel uses 1 min encodes ~1 min. Re-run with --force after the cut changes.
Idempotent: outputs that already exist are skipped unless --force. The
source files are never modified.
"""
import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _venv  # noqa: E402,F401
import _heavy  # noqa: E402

VIDEO = {".mov", ".mp4"}
# Apple's hardware H.264 encoder: ~2× faster than libx264 -preset medium, 41 dB PSNR against it (visually the
# same; measured 20261215).
VENC = ["-c:v", "h264_videotoolbox", "-q:v", "65"]
PHOTO = {".heic", ".jpg", ".jpeg"}
PNG = {".png"}


def source_fps(path):
    """The video stream's rate snapped to a whole number (59.94 → 60); 30 if unknown.
    Counted as frames / stream duration: some iPhone clips carry a wrong avg_frame_rate
    (IMG_1486, 2026-12-14: 2486 frames in 41.45 s but avg_frame_rate 28.69 → was prepped at 29)."""
    vals = dict(zip(("avg", "dur", "n"), probe(path, "stream=avg_frame_rate,duration,nb_frames", "v:0").split(",")))
    try:
        r = float(vals["n"]) / float(vals["dur"])
    except (KeyError, ValueError, ZeroDivisionError):
        num, _, den = vals.get("avg", "0/1").partition("/")
        try:
            r = float(num) / float(den or 1)
        except (ValueError, ZeroDivisionError):
            return 30
    return round(r) if r > 0 else 30


def normalize(src, dest, fps=30):
    tmp = dest.with_name(dest.stem + ".tmp.mov")
    gop = str(max(1, round(fps / 2)))
    r = subprocess.run([
        "ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(src),
        "-vf", f"scale=1080:-2:flags=lanczos,fps={fps},format=yuv420p",
        *VENC, "-g", gop, "-keyint_min", gop,
        "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709",
        "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-movflags", "+faststart", str(tmp)])
    if r.returncode != 0:
        tmp.unlink(missing_ok=True)
        sys.exit(f"Error: ffmpeg failed on {src}")
    os.replace(tmp, dest)


def take_ranges(takes_js, margin):
    """{src stem: [(a, b), ...]} source ranges a reel plays (takes.js from/to ± margin, merged per file)."""
    import re
    text = Path(takes_js).read_text(encoding="utf-8")
    rng = {}
    for m in re.finditer(r'src:\s*"([^"]+)",\s*from:\s*([\d.]+),\s*to:\s*([\d.]+)', text):
        rng.setdefault(m.group(1).lower(), []).append((max(0.0, float(m.group(2)) - margin), float(m.group(3)) + margin))
    out = {}
    for k, v in rng.items():
        merged = []
        for a, b in sorted(v):
            if merged and a <= merged[-1][1] + 2 * margin:
                merged[-1][1] = max(merged[-1][1], b)
            else:
                merged.append([a, b])
        out[k] = merged
    return out


def prep_ranges(src, dest, ranges, fps, tmp):
    """Like normalize(), but only `ranges` (source s) get real picture: the output keeps the source's full
    length (so every source time in takes.js stays valid) with black frames between the ranges and the full
    audio. HDR ranges are tone-mapped by avconvert --start/--duration. A 10-min clip whose reel uses 1 min
    costs ~1 min of encoding instead of ~10."""
    dur = float(probe(src, "format=duration") or 0)
    w, h = out_size(src)
    hdr = any(t in probe(src, "stream=color_transfer", "v:0") for t in ("arib-std-b67", "smpte2084"))
    gop = str(max(1, round(fps / 2)))
    parts, t, k = [], 0.0, 0
    blacks = {}

    def black(frames):
        if frames not in blacks:
            blacks[frames] = Path(tmp) / f"black{frames}.mp4"
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=black:s={w}x{h}:r={fps}",
                            "-frames:v", str(frames), *VENC, "-g", gop, "-pix_fmt", "yuv420p", str(blacks[frames])], check=True)
        return blacks[frames]
    edges = [(max(0.0, round(a * fps) / fps), min(dur, round(b * fps) / fps)) for a, b in ranges]
    for a, b in edges + [(dur, dur)]:
        if a - t >= 1 / fps:                                   # black gap: one encoded 1 s clip, listed again
            n = round((a - t) * fps)                           # and again (copying is free) + a remainder clip —
            parts += [black(fps)] * (n // fps)                 # encoding 300 s of black frames took ~75 s
            if n % fps:
                parts.append(black(n % fps))
        if b - a >= 1 / fps:                                   # real picture
            seg_src, ss = src, a
            if hdr:
                sdr = Path(tmp) / f"s{k:03d}.mov"
                subprocess.run(["avconvert", "-s", str(src), "-p", "Preset1920x1080", "-o", str(sdr), "--replace",
                                "--start", f"{a:.4f}", "--duration", f"{b - a + 0.2:.4f}"], stdin=subprocess.DEVNULL,
                               capture_output=True, check=True)
                seg_src, ss = sdr, 0.0
            seg = Path(tmp) / f"p{k:03d}.mp4"
            k += 1
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-ss", f"{ss:.4f}", "-i", str(seg_src), "-an",
                            "-vf", f"scale={w}:{h}:flags=lanczos,fps={fps},format=yuv420p", "-frames:v", str(round((b - a) * fps)),
                            *VENC, "-g", gop, str(seg)], check=True)
            parts.append(seg)
            t = b
        t = max(t, a)
    lst = Path(tmp) / "parts.txt"
    lst.write_text("".join(f"file '{q}'\n" for q in parts))
    out = dest.with_name(dest.stem + ".tmp.mov")
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-i", str(src),
                    "-map", "0:v", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-ar", "48000",
                    "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709",
                    "-movflags", "+faststart", str(out)], check=True)
    os.replace(out, dest)


def out_size(src):
    """1080 wide, the source's DISPLAY aspect kept (rotation tag applied): a vertical iPhone clip → 1080×1920, a
    landscape screen/laptop recording → 1080×608 (it used to be stretched to 1920 tall)."""
    sw, sh = (int(x) for x in probe(src, "stream=width,height", "v:0").split(",")[:2])
    rot = probe(src, "stream_side_data=rotation", "v:0").split("\n")[0].strip()
    if rot and abs(int(float(rot))) % 180 == 90:
        sw, sh = sh, sw
    return 1080, max(2, round(1080 * sh / sw / 2) * 2)


def probe(path, entries, stream=None):
    cmd = ["ffprobe", "-v", "error"] + (["-select_streams", stream] if stream else []) + ["-show_entries", entries, "-of", "csv=p=0", str(path)]
    return subprocess.run(cmd, capture_output=True, text=True).stdout.strip()


def recorded_at(path):
    t = probe(path, "format_tags=com.apple.quicktime.creationdate")
    if t:
        try:
            return datetime.fromisoformat(t.replace("Z", "+00:00")).timestamp()
        except ValueError:
            pass
    st = path.stat()
    return getattr(st, "st_birthtime", st.st_mtime)


def clean_base(base):
    base = base.replace("_singular_display_fullPicture", "").replace("_singular_display", "").replace(" ", "_")
    if base.count("-") >= 4:  # "<name>-<uuid-ish>-…" export suffixes
        base = base.split("-", 1)[0]
    return base


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--normalize", metavar="MEDIA_DIR", type=Path, help="re-encode the *.mov already in MEDIA_DIR in place")
    p.add_argument("--keep-names", action="store_true")
    p.add_argument("--start", type=int, default=1)
    p.add_argument("--force", action="store_true")
    p.add_argument("--fps", default="source", help="output frame rate: source (default: the original's, snapped to a whole number) or a number, e.g. 30")
    p.add_argument("--only", type=Path, metavar="TAKES_JS", help="encode only the ranges this takes.js plays (± --margin); rest black, full audio")
    p.add_argument("--margin", type=float, default=1.0, help="seconds of real picture kept around each --only range")
    p.add_argument("src_dir", nargs="?", type=Path)
    p.add_argument("media_dir", nargs="?", type=Path)
    a = p.parse_args()
    _heavy.heavy()  # one heavy job at a time on this machine
    if a.fps != "source" and not a.fps.isdigit():
        p.error("--fps: 'source' or a whole number")
    rate = (lambda f: source_fps(f)) if a.fps == "source" else (lambda f: int(a.fps))
    only = take_ranges(a.only, a.margin) if a.only else None

    if a.normalize:
        for f in sorted(a.normalize.glob("*.mov")):
            fps = rate(f)
            print(f"normalize {f.name} ({fps} fps)")
            normalize(f, f, fps)
        return
    if not (a.src_dir and a.media_dir):
        p.error("give <src_dir> <media_dir>")
    src_dir, out = a.src_dir, a.media_dir
    if not src_dir.is_dir():
        sys.exit(f"Error: {src_dir} is not a directory")
    out.mkdir(parents=True, exist_ok=True)
    # same folder (+ --keep-names, case-insensitive APFS) would re-encode the raw takes over themselves
    if src_dir.resolve() == out.resolve():
        sys.exit("Error: <media_dir> must differ from <src_dir>")

    files = [f for f in src_dir.iterdir() if f.is_file() and not f.name.startswith(".")
             and f.suffix.lower() in VIDEO | PHOTO | PNG]
    if not files:
        sys.exit(f"Error: no media in {src_dir}")
    files = sorted(files, key=lambda f: (recorded_at(f), f.name))

    done = skipped = 0
    with tempfile.TemporaryDirectory() as tmp:
        for i, f in enumerate(files, start=a.start):
            name = f.stem if a.keep_names else f"{i:02d}_{clean_base(f.stem)}"
            ext = f.suffix.lower()
            dest = out / (name + (".jpg" if ext in PHOTO else ".png" if ext in PNG else ".mov"))
            if dest.exists() and not a.force:
                skipped += 1
                continue
            if ext in PHOTO:
                r = subprocess.run(["sips", "-s", "format", "jpeg", "-Z", "2560", str(f), "--out", str(dest)], capture_output=True)
                if r.returncode != 0:
                    sys.exit(f"Error: sips failed on {f}")
            elif ext in PNG:
                shutil.copyfile(f, dest)
            elif only is not None:
                rngs = only.get(f.stem.lower()) or only.get(name.lower())
                if not rngs:
                    skipped += 1
                    continue
                fps = rate(f)
                prep_ranges(f, dest, rngs, fps, tmp)
                print(f"{dest.name} ← {f.name}  ({fps} fps, {len(rngs)} range(s), {sum(b - a for a, b in rngs):.0f} s real picture)")
                done += 1
                continue
            else:
                src = f
                fps = rate(f)  # from the original: avconvert's output rate is not guaranteed
                trc = probe(f, "stream=color_transfer", "v:0")
                if "arib-std-b67" in trc or "smpte2084" in trc:
                    sdr = Path(tmp) / "sdr.mov"
                    r = subprocess.run(["avconvert", "-s", str(f), "-p", "Preset1920x1080", "-o", str(sdr), "--replace"],
                                       stdin=subprocess.DEVNULL, capture_output=True)
                    if r.returncode != 0:
                        sys.exit(f"Error: avconvert failed on {f}")
                    src = sdr
                normalize(src, dest, fps)
            done += 1
            print(f"{dest.name} ← {f.name}" + ("" if ext in PHOTO | PNG else f"  ({fps} fps)"))
    print(f"✓ {done} prepared, {skipped} already there → {out}")


if __name__ == "__main__":
    main()
