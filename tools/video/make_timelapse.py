#!/usr/bin/env python3
"""
make_timelapse.py — squeeze long footage (one or many clips, e.g. 90 min of "me building it") into one
short timelapse file that Remotion plays at normal speed, plus a time map for a clock / progress overlay.

  tools/video/make_timelapse.py <clip>… --out <dir>/build.mov [--duration 20] [--fps source|N]
      [--trim IMG_1631.MOV=30-1600] [--cut IMG_1631.MOV=1315-1390] [--map build.json] [--sheet build.jpg]

Inputs: clips in the order they should play (default: as given). --trim <name>=<a>-<b> uses only that
range of one clip (seconds; "a-" = to the end); repeat the flag for several clips. --cut <name>=<a>-<b>
leaves a range OUT (someone walks in, a bad moment); repeatable, also several per clip.
Outputs:
  - <out>: the timelapse, <duration> s at --fps (default the first clip's rate, 59.94 → 60), no audio.
    iPhone HDR (HLG) sources stay HLG (HEVC 10-bit, same color tags) — run prep_media.py on the folder
    afterwards like any iPhone clip (avconvert tone-maps it to SDR); SDR sources come out as H.264.
  - --map (default <out>.json): {fps, frames, duration, speed, sources: [...],
      samples: [{f, file, t, wall}]} — output frame f shows `file` at source time t, recorded at wall-clock
      `wall` (unix s, from the clip's quicktime creationdate) → a kit overlay can count the real hours.
  - --sheet (default <out>.jpg): labeled grid of 12 output frames (look at it before using the file).
How it decides: every clip's output share is proportional to its (trimmed) length, so the speed is constant
across clips. Only keyframes are decoded (-skip_frame nokey; iPhone ≈ 1 per second), which is what makes
90 min of 1080p60 HEVC take a minute or two instead of a full decode; the `fps` filter then picks evenly
spaced ones. A target speed finer than the keyframe spacing (a short clip, or a long --duration) would
repeat frames — the tool says so; then use a shorter --duration or play that part in Remotion directly.
Re-running overwrites <out>, never a source file.
"""
import argparse
import json
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _venv  # noqa: E402,F401
import _heavy  # noqa: E402
import _frames  # noqa: E402


def probe(path, entries, stream="v:0"):
    cmd = ["ffprobe", "-v", "error", "-select_streams", stream, "-show_entries", entries, "-of", "json", str(path)]
    return json.loads(subprocess.run(cmd, capture_output=True, text=True, check=True).stdout)


def info(path):
    s = probe(path, "stream=avg_frame_rate,nb_frames,duration,color_transfer,color_primaries,color_space")["streams"][0]
    fmt = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration:format_tags=com.apple.quicktime.creationdate",
                                     "-of", "json", str(path)], capture_output=True, text=True, check=True).stdout)["format"]
    dur = float(fmt["duration"])
    try:
        fps = float(s["nb_frames"]) / float(s["duration"])
    except (KeyError, ValueError, ZeroDivisionError):
        n, d = s.get("avg_frame_rate", "30/1").split("/")
        fps = float(n) / float(d or 1)
    created = fmt.get("tags", {}).get("com.apple.quicktime.creationdate")
    wall = datetime.fromisoformat(created.replace("Z", "+00:00")).timestamp() if created else path.stat().st_mtime
    return {"dur": dur, "fps": fps, "wall": wall, "hlg": s.get("color_transfer") == "arib-std-b67",
            "tags": {k: s.get(k) for k in ("color_transfer", "color_primaries", "color_space")}}


def keyframe_gap(path, probe_s=30):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-skip_frame", "nokey", "-read_intervals", f"0%+{probe_s}",
                          "-show_entries", "frame=pts_time", "-of", "csv=p=0", str(path)], capture_output=True, text=True).stdout.split()
    ts = [float(t) for t in out if t]
    return (ts[-1] - ts[0]) / (len(ts) - 1) if len(ts) > 1 else 1.0


def parse_trims(items):
    trims = {}
    for it in items or []:
        name, _, rng = it.partition("=")
        a, _, b = rng.partition("-")
        trims[name] = (float(a or 0), float(b) if b else None)
    return trims


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("clips", nargs="+", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--duration", type=float, default=20.0, help="output length in seconds (default 20)")
    ap.add_argument("--fps", default="source", help="source (first clip's rate, rounded) or a number")
    ap.add_argument("--trim", action="append", help="<clip name>=<a>-<b> seconds; repeatable")
    ap.add_argument("--cut", action="append", help="<clip name>=<a>-<b> seconds left OUT of that clip (a bad moment); repeatable")
    ap.add_argument("--map", type=Path)
    ap.add_argument("--sheet", type=Path)
    a = ap.parse_args()
    _heavy.heavy()  # one heavy job at a time on this machine

    trims = parse_trims(a.trim)
    cuts = {}
    for it in a.cut or []:
        name, _, rng = it.partition("=")
        x, _, y = rng.partition("-")
        cuts.setdefault(name, []).append((float(x), float(y)))
    srcs = []
    for p in a.clips:
        if not p.exists():
            sys.exit(f"Error: {p} not found")
        i = info(p)
        t0, t1 = trims.get(p.name, (0.0, None))
        t1 = min(t1 if t1 is not None else i["dur"], i["dur"])
        if t1 - t0 < 1:
            print(f"  skip {p.name}: {t1 - t0:.1f} s")
            continue
        # --cut ranges split the clip into pieces; each piece is sampled like a clip of its own
        pieces, t = [], t0
        for c0, c1 in sorted(cuts.get(p.name, [])):
            if c0 > t:
                pieces.append((t, min(c0, t1)))
            t = max(t, c1)
        pieces.append((t, t1))
        srcs += [{"path": p, **i, "a": x, "b": y} for x, y in pieces if y - x >= 1]
    if not srcs:
        sys.exit("Error: no usable clips")
    fps = round(srcs[0]["fps"]) if a.fps == "source" else int(a.fps)
    total_src = sum(s["b"] - s["a"] for s in srcs)
    frames = round(a.duration * fps)
    speed = total_src / a.duration
    hlg = all(s["hlg"] for s in srcs)

    # frames per clip, proportional to length (largest remainder so they sum to `frames`)
    raw = [(s["b"] - s["a"]) / total_src * frames for s in srcs]
    counts = [int(r) for r in raw]
    for k in sorted(range(len(raw)), key=lambda k: raw[k] - counts[k], reverse=True)[: frames - sum(counts)]:
        counts[k] += 1

    a.out.parent.mkdir(parents=True, exist_ok=True)
    enc = (["-c:v", "hevc_videotoolbox", "-profile:v", "main10", "-pix_fmt", "p010le", "-q:v", "70", "-tag:v", "hvc1",
            "-color_trc", "arib-std-b67", "-color_primaries", "bt2020", "-colorspace", "bt2020nc"] if hlg
           else ["-c:v", "h264_videotoolbox", "-q:v", "65", "-pix_fmt", "yuv420p"])
    samples, f0 = [], 0
    with tempfile.TemporaryDirectory() as tmp:
        parts = []
        for k, (s, n) in enumerate(zip(srcs, counts)):
            if n <= 0:
                continue
            span = s["b"] - s["a"]
            step = span / n
            gap = keyframe_gap(s["path"])
            if step < gap * 0.9:
                print(f"  ! {s['path'].name}: {step:.2f} s per output frame < keyframe gap {gap:.2f} s — frames will repeat")
            part = Path(tmp) / f"p{k:02d}.mov"
            # fps picks n evenly spaced keyframes; settb+setpts=N re-times them 1 output frame apart (setpts=N/(fps*TB) in the
            # fps filter's coarse time base rounds to duplicates); the last fps= only stamps the stream rate
            vf = f"fps={n / span:.9f},trim=end_frame={n},settb=1/{fps},setpts=N,fps={fps}"  # -ss before -i: starts at 0
            cmd = ["ffmpeg", "-y", "-v", "error", "-skip_frame", "nokey", "-ss", f"{s['a']:.3f}", "-to", f"{s['b']:.3f}",
                   "-i", str(s["path"]), "-an", "-vf", vf,
                   *enc, str(part)]
            print(f"  [{k + 1}/{len(srcs)}] {s['path'].name}: {span / 60:.1f} min → {n} frames ({n / fps:.1f} s)")
            subprocess.run(cmd, check=True)
            got = int(probe(part, "stream=nb_frames")["streams"][0].get("nb_frames") or n)
            for j in range(got):
                t = s["a"] + (j + 0.5) * span / got
                samples.append({"f": f0 + j, "file": s["path"].name, "t": round(t, 2), "wall": round(s["wall"] + t, 1)})
            f0 += got
            parts.append(part)
        lst = Path(tmp) / "list.txt"
        lst.write_text("".join(f"file '{p}'\n" for p in parts))
        gop = ["-g", str(max(1, fps // 2))]
        # re-encode the joined parts once: one GOP structure, constant rate, faststart
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-an", "-r", str(fps),
                        *enc, *gop, "-movflags", "+faststart", str(a.out)], check=True)

    out_frames = f0
    meta = {"fps": fps, "frames": out_frames, "duration": round(out_frames / fps, 3), "speed": round(speed, 1), "hlg": hlg,
            "sources": [{"file": s["path"].name, "from": s["a"], "to": s["b"], "wall": s["wall"]} for s in srcs], "samples": samples}
    map_path = a.map or a.out.with_suffix(".json")
    map_path.write_text(json.dumps(meta, indent=1))

    sheet = a.sheet or a.out.with_suffix(".jpg")
    tiles = []
    for k in range(12):
        f = min(out_frames - 1, round((k + 0.5) * out_frames / 12))
        img = _frames.grab(a.out, f / fps, width=270)
        sm = samples[f] if f < len(samples) else None
        lab = f"{f / fps:.1f}s  {sm['file']} {sm['t']:.0f}s" if sm else f"{f / fps:.1f}s"
        clock = datetime.fromtimestamp(sm["wall"]).strftime("%H:%M") if sm else ""
        tiles.append(_frames.labeled(img, top=lab, bottom=clock) if img is not None else _frames.blank(270, 480))
    import cv2
    cv2.imwrite(str(sheet), _frames.grid(tiles, cols=6))
    print(f"✓ {out_frames} frames ({out_frames / fps:.1f} s @ {fps}) = {total_src / 60:.1f} min at ×{speed:.0f}"
          f"{' (HLG: run prep_media.py next)' if hlg else ''} → {a.out}  map {map_path}  sheet {sheet}")


if __name__ == "__main__":
    main()
