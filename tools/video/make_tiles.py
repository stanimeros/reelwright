#!/usr/bin/env python3
"""make_tiles.py — small muted clips for a wall / cloud of many videos playing at once (kit ClipCloud).

  tools/video/make_tiles.py <tiles.tsv> --out public/<client>/clips/<CLIP>/media/tiles [--length 16] [--width 480] [--fps 30]
                            [--only name,name] [--force] [--sheet tiles.jpg]

One row per piece: name <tab> source <tab> start s <tab> seconds <tab> aspect (9:16 default, 16:9, 4:5 …) <tab> crop x,y (0–1, default 0.5,0.5)
  - a source may be a photo (jpg / png / webp): shown for its seconds, start is ignored
  - rows with the same name play one after the other in the same tile (hard cuts inside it)
  - every tile ends up --length seconds long: one with less footage plays forward, backward, forward … so it never jumps or freezes
  - lines starting with # are skipped; paths are relative to the repo root
Each tile is H.264, no sound, keyframe every 0.5 s: two dozen of them decode together where the 1080p originals would stall.
The sheet has a row per tile (first frame … last frame): OPEN IT. Idempotent: rebuilds a tile only when its rows, the settings or
a source changed (kept in <out>/tiles.json).
"""
import _venv  # noqa: F401
import _heavy
import argparse, json, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PHOTO = {".jpg", ".jpeg", ".png", ".webp"}


def read_rows(tsv):
    tiles = {}
    for n, line in enumerate(tsv.read_text().splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        c = [x.strip() for x in line.split("\t")]
        if len(c) < 4:
            sys.exit(f"✗ {tsv.name}:{n}: needs name, source, start, seconds (tabs)")
        src = Path(c[1]) if Path(c[1]).is_absolute() else ROOT / c[1]
        if not src.exists():
            sys.exit(f"✗ {tsv.name}:{n}: no such file {src}")
        x, y = map(float, (c[5] if len(c) > 5 and c[5] else "0.5,0.5").split(","))
        tiles.setdefault(c[0], []).append({"src": str(src), "from": float(c[2]), "dur": float(c[3]),
                                           "aspect": c[4] if len(c) > 4 and c[4] else "9:16", "x": x, "y": y})
    return tiles


def make(name, rows, out, a):
    aw, ah = map(float, rows[0]["aspect"].split(":"))
    w, h = a.width, round(a.width * ah / aw / 2) * 2
    if aw > ah:  # landscape: same area as a portrait tile, not the same width
        h = a.width; w = round(h * aw / ah / 2) * 2
    cmd = ["ffmpeg", "-v", "error", "-y"]
    chain = []
    for i, r in enumerate(rows):
        if Path(r["src"]).suffix.lower() in PHOTO:
            cmd += ["-loop", "1", "-framerate", str(a.fps), "-t", str(r["dur"]), "-i", r["src"]]
        else:
            cmd += ["-threads", "2", "-ss", str(r["from"]), "-t", str(r["dur"]), "-i", r["src"]]
        chain.append(f"[{i}:v:0]fps={a.fps},scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}:(iw-ow)*{r['x']}:(ih-oh)*{r['y']},setsar=1,format=yuv420p[v{i}]")
    chain.append("".join(f"[v{i}]" for i in range(len(rows))) + f"concat=n={len(rows)}:v=1[j]")
    have = sum(r["dur"] for r in rows)
    if have < a.length - 0.05:
        chain.append("[j]split[f][b];[b]reverse[r];[f][r]concat=n=2:v=1,loop=loop=-1:size=32767,setpts=N/FRAME_RATE/TB[o]")
    else:
        chain.append("[j]null[o]")
    tmp = out / f"{name}.tmp.mp4"
    cmd += ["-filter_complex", ";".join(chain), "-map", "[o]", "-an", "-t", str(a.length), "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
            "-threads", "3", "-g", str(max(1, a.fps // 2)), "-bf", "0", "-movflags", "+faststart", str(tmp)]
    r = subprocess.run(cmd, capture_output=True, text=True)
    n = 0
    if not r.returncode:
        q = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=nb_frames", "-of", "csv=p=0", str(tmp)], capture_output=True, text=True).stdout.strip().strip(",")
        n = int(q or 0)
    if n < a.length * a.fps - 2:  # a row that runs past the end of its source
        tmp.unlink(missing_ok=True)
        return f"{name}: " + (r.stderr.strip()[:300] or f"only {n / a.fps:.1f} of {a.length} s — a row runs past the end of its source?")
    tmp.replace(out / f"{name}.mp4")
    return None


def sheet(names, out, a):
    from PIL import Image, ImageDraw
    cols, th = 8, 170
    im = Image.new("RGB", (cols * 100 * 2 + 20, (th + 18) * ((len(names) + 1) // 2)))
    d = ImageDraw.Draw(im)
    with tempfile.TemporaryDirectory() as t:
        def strip(n):
            p = Path(t) / f"{n}.jpg"
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(out / f"{n}.mp4"), "-vf",
                            f"fps={cols / a.length},scale=96:{th}:force_original_aspect_ratio=decrease:force_divisible_by=2,pad=100:{th},tile={cols}x1", "-frames:v", "1", str(p)])
            return p
        with ThreadPoolExecutor(4) as ex:
            for i, p in enumerate(ex.map(strip, names)):
                x, y = (i % 2) * (cols * 100 + 20), (i // 2) * (th + 18)
                if p.exists():
                    im.paste(Image.open(p), (x, y + 16))
                d.text((x + 3, y + 2), names[i], fill="yellow")
    im.save(a.sheet, quality=85)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("tsv", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--length", type=float, default=16)
    ap.add_argument("--width", type=int, default=480)
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--only", default="")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--sheet", type=Path)
    a = ap.parse_args()
    tiles = read_rows(a.tsv)
    only = [x for x in a.only.split(",") if x]
    if set(only) - set(tiles):
        sys.exit(f"✗ not in {a.tsv.name}: {', '.join(set(only) - set(tiles))}")
    a.out.mkdir(parents=True, exist_ok=True)
    rec_f = a.out / "tiles.json"
    rec = json.loads(rec_f.read_text()) if rec_f.exists() else {}
    key = {n: {"rows": r, "set": [a.length, a.width, a.fps], "mtime": [Path(x["src"]).stat().st_mtime for x in r]} for n, r in tiles.items()}
    todo = [n for n in (only or tiles) if a.force or rec.get(n) != key[n] or not (a.out / f"{n}.mp4").exists()]
    _heavy.heavy()
    bad = []
    with ThreadPoolExecutor(3) as ex:
        for n, err in zip(todo, ex.map(lambda n: make(n, tiles[n], a.out, a), todo)):
            if err:
                bad.append(err)
            else:
                rec[n] = key[n]
    rec_f.write_text(json.dumps(rec, ensure_ascii=False, indent=1))
    for e in bad:
        print("✗", e)
    if a.sheet:
        sheet([n for n in (only or tiles) if (a.out / f"{n}.mp4").exists()], a.out, a)
    print(f"{'✗' if bad else '✓'} {len(todo) - len(bad)} made, {len(only or tiles) - len(todo)} up to date → {a.out}" + (f" · {a.sheet}" if a.sheet else ""))
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
