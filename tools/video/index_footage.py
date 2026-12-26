#!/usr/bin/env python3
"""
index_footage.py — catalogue a folder of footage (vlog / b-roll / photos, with
or without talking) so the agent can see what is there and label it, without
opening every file.

  tools/video/index_footage.py <dir> [--out <dir>/footage_index.json]
      [--sheets <dir>/_index] [--frames 8] [--transcribe] [--hotwords "..."] [--force]
  tools/video/index_footage.py <dir> --label <file> "beach, sunset, drone"   # set labels
  tools/video/index_footage.py <dir> --label <file> ""                        # clear labels

Per file (recording order) in footage_index.json:
  {file, kind: video|photo, created, dur, w, h, fps, orientation,
   speech: 0..1 share of the clip with voice (Silero VAD + energy; a voice
     buried in plane/wind noise can still read low — --transcribe to be sure),
   face: 0..1 share of sampled frames with a big face (selfie / talking head),
   scenes: [t, ...] picture jumps,
   motion: 0..100 average frame-to-frame change (≈0 tripod, high = walking/pan),
   text: fast transcript (only with --transcribe, only clips with speech),
   sheet: per-file contact sheet, labels: [...]}
Sheets:
  _index/overview_p1.jpg …  one tile per file (middle frame) with its number,
                            name, duration, speech %, scene count — read these
                            first and label from them
  _index/<stem>.jpg         per-file strip: --frames evenly spaced + one per
                            scene change (≤ 12), for clips you need to look into

Re-runs are incremental (a file whose size didn't change is skipped unless
--force) and labels are never overwritten by a re-index. Nothing is moved,
renamed or converted — prep_media.py does that once you've picked.
"""
import argparse
import json
import subprocess
from datetime import datetime, timezone
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _venv  # noqa: E402,F401
import _heavy  # noqa: E402
import cv2  # noqa: E402
import numpy as np  # noqa: E402

import _audio as A  # noqa: E402
import _frames as F  # noqa: E402

TILE_W = 220
MAX_FRAMES = 12
OVERVIEW_PER_PAGE = 24


def media_files(d):
    return sorted(f for f in d.iterdir()
                  if f.is_file() and not f.name.startswith(".")
                  and f.suffix.lower() in F.VIDEO_EXT | F.PHOTO_EXT)


_VAD_CHILD = r"""
import json, subprocess, sys
import numpy as np
from faster_whisper.vad import VadOptions, get_speech_timestamps
out = {}
for p in sys.argv[1:]:
    r = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", p, "-vn", "-ac", "1", "-ar", "16000",
                        "-f", "f32le", "-"], capture_output=True)
    a = np.frombuffer(r.stdout, np.float32)
    ts = get_speech_timestamps(a, VadOptions(min_silence_duration_ms=300)) if len(a) else []
    out[p] = sum(x["end"] - x["start"] for x in ts) / 16000
print(json.dumps(out))
"""


def vad_seconds(paths):
    """{path: seconds of speech} from Silero VAD (bundled with faster-whisper).
    Runs in a child process: faster-whisper pulls in PyAV, whose ffmpeg dylibs
    clash with OpenCV's in one process."""
    if not paths:
        return {}
    r = subprocess.run([sys.executable, "-c", _VAD_CHILD, *map(str, paths)], capture_output=True, text=True)
    try:
        return json.loads(r.stdout.strip().splitlines()[-1])
    except (IndexError, json.JSONDecodeError):
        print(f"  ⚠ VAD failed, energy detector only: {r.stderr.strip()[-200:]}", file=sys.stderr)
        return {}


def speech_share(path, dur, vad_s=0.0):
    """Share of the clip with speech: max of Silero VAD (hears a voice under
    engine/wind noise) and the energy detector (clean close-mic speech)."""
    try:
        db = A.file_envelope(path)
    except RuntimeError:
        return 0.0
    lv = A.Levels(db)
    energy = 0.0
    if lv.peak >= -45 and lv.peak - lv.floor >= 15:  # else silence / room tone only
        energy = sum(e - s for s, e in A.voice_regions(db, lv))
    return round(min(1.0, max(vad_s, energy) / max(dur, 0.1)), 2)


_face = None


def has_face(img):
    """A face filling a good part of the frame (selfie / talking head)."""
    global _face
    if _face is None:
        _face = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    faces = _face.detectMultiScale(g, 1.15, 5, minSize=(g.shape[1] // 6, g.shape[1] // 6))
    return len(faces) > 0


def photo_taken(path):
    """EXIF DateTimeOriginal of a photo (copied files lose their birth time)."""
    try:
        from PIL import Image
        ex = Image.open(path).getexif()
        t = ex.get_ifd(0x8769).get(36867) or ex.get(306)
        return datetime.strptime(t, "%Y:%m:%d %H:%M:%S").isoformat() if t else None
    except Exception:  # noqa: BLE001
        return None


def photo_img(path, width):
    img = cv2.imread(str(path))
    if img is None:  # HEIC etc. — let ffmpeg decode it
        img = F.grab(path, 0, width)
    if img is None:
        return None
    return cv2.resize(img, (width, max(2, int(img.shape[0] * width / img.shape[1]))))


def file_sheet(path, e, n_frames, out):
    dur = e["dur"]
    times = [dur * (i + 0.5) / n_frames for i in range(n_frames)]
    marks = {round(t, 2) for t in e["scenes"]}
    times = sorted(set(round(t, 2) for t in times) | {round(min(t + 0.2, dur - 0.05), 2) for t in marks})
    if len(times) > MAX_FRAMES:
        keep = np.linspace(0, len(times) - 1, MAX_FRAMES).round().astype(int)
        times = [times[i] for i in keep]
    tiles, faces = [], 0
    for t in times:
        img = F.grab(path, t, TILE_W)
        if img is None:
            continue
        faces += has_face(img)
        scene = any(abs(t - (m + 0.2)) < 0.06 or abs(t - m) < 0.06 for m in marks)
        tiles.append(F.labeled(img, bottom=f"{t:.1f}s" + ("  scene" if scene else ""),
                               color=F.YELLOW if scene else F.WHITE))
    if not tiles:
        return None, 0.0
    sheet = F.grid(tiles, cols=min(6, len(tiles)))
    cv2.imwrite(str(out), sheet, [cv2.IMWRITE_JPEG_QUALITY, 80])
    return out, round(faces / len(tiles), 2)


def overview(entries, d, sheets_dir):
    tiles = []
    for n, e in enumerate(entries, 1):
        p = d / e["file"]
        if e["kind"] == "photo":
            img = photo_img(p, TILE_W)
        else:
            img = F.grab(p, e["dur"] / 2, TILE_W)
        if img is None:
            img = F.blank(TILE_W, int(TILE_W * 16 / 9))
        if img.shape[0] > TILE_W * 16 // 9:  # keep tiles one size: crop very tall ones
            img = img[: TILE_W * 16 // 9]
        img = cv2.resize(img, (TILE_W, max(2, img.shape[0])))
        top = f"#{n} {Path(e['file']).stem}"
        if e["kind"] == "photo":
            bottom = "photo"
        else:
            bottom = f"{e['dur']:.0f}s"
            if e["speech"] >= 0.15:
                bottom += f" · talk {int(e['speech'] * 100)}%"
            if e.get("face", 0) >= 0.5:
                bottom += " · face"
            if e["scenes"]:
                bottom += f" · {len(e['scenes'])} cuts"
        if e.get("labels"):
            bottom += " · " + ", ".join(e["labels"])
        tiles.append(F.labeled(img, top=top, bottom=bottom))
    h = max(t.shape[0] for t in tiles)
    tiles = [np.pad(t, ((0, h - t.shape[0]), (0, 0), (0, 0)), constant_values=20) for t in tiles]
    pages = []
    for i in range(0, len(tiles), OVERVIEW_PER_PAGE):
        out = sheets_dir / f"overview_p{i // OVERVIEW_PER_PAGE + 1}.jpg"
        cv2.imwrite(str(out), F.grid(tiles[i:i + OVERVIEW_PER_PAGE], cols=6), [cv2.IMWRITE_JPEG_QUALITY, 80])
        pages.append(out)
    for old in sheets_dir.glob("overview_p*.jpg"):
        if old not in pages:
            old.unlink()
    return pages


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("dir", type=Path)
    p.add_argument("--out", type=Path, help="default <dir>/footage_index.json")
    p.add_argument("--sheets", type=Path, help="default <dir>/_index")
    p.add_argument("--frames", type=int, default=8, help="evenly spaced frames per file sheet")
    p.add_argument("--transcribe", action="store_true", help="fast-transcribe clips with speech (whisper small)")
    p.add_argument("--hotwords", help="brand names for --transcribe")
    p.add_argument("--force", action="store_true", help="re-index files already in the index")
    p.add_argument("--label", nargs=2, metavar=("FILE", "LABELS"), help='set labels: FILE "a, b, c"')
    a = p.parse_args()
    _heavy.heavy()  # one heavy job at a time on this machine

    d = a.dir
    if not d.is_dir():
        sys.exit(f"error: {d} is not a folder")
    out = a.out or d / "footage_index.json"
    sheets_dir = a.sheets or d / "_index"
    index = {e["file"]: e for e in json.loads(out.read_text(encoding="utf-8"))} if out.exists() else {}

    if a.label:
        name, labels = Path(a.label[0]).name, a.label[1]
        if name not in index:
            sys.exit(f"error: {name} is not in {out} — index the folder first")
        index[name]["labels"] = [x.strip() for x in labels.split(",") if x.strip()]
        entries = sorted(index.values(), key=lambda e: (e.get("created") or "", e["file"]))
        out.write_text(json.dumps(entries, ensure_ascii=False, indent=1), encoding="utf-8")
        sheets_dir.mkdir(parents=True, exist_ok=True)
        overview(entries, d, sheets_dir)
        print(f"✓ {name}: {index[name]['labels']}")
        return

    files = media_files(d)
    if not files:
        sys.exit(f"error: no video/photo files in {d}")
    sheets_dir.mkdir(parents=True, exist_ok=True)
    todo = [f for f in files if a.force or f.name not in index or index[f.name].get("size") != f.stat().st_size]
    vad = vad_seconds([f for f in todo if f.suffix.lower() in F.VIDEO_EXT])
    for n, f in enumerate(todo, 1):
        print(f"[{n}/{len(todo)}] {f.name}", file=sys.stderr)
        meta = F.probe(f)
        kind = "photo" if f.suffix.lower() in F.PHOTO_EXT else "video"
        st = f.stat()
        created = meta["created"] or (photo_taken(f) if kind == "photo" else None) or datetime.fromtimestamp(getattr(st, "st_birthtime", st.st_mtime),
                                                            timezone.utc).isoformat()
        e = {"file": f.name, "kind": kind, "size": st.st_size, "created": created,
             "dur": round(meta["dur"], 2) if kind == "video" else 0.0, "w": meta["w"], "h": meta["h"],
             "fps": meta["fps"] if kind == "video" else None,
             "orientation": "portrait" if meta["h"] > meta["w"] else "landscape" if meta["w"] > meta["h"] else "square",
             "speech": 0.0, "scenes": [], "motion": 0.0, "text": None,
             "labels": index.get(f.name, {}).get("labels", [])}
        if kind == "video":
            e["speech"] = speech_share(f, e["dur"], vad.get(str(f), 0.0)) if meta["has_audio"] else 0.0
            e["scenes"], e["motion"] = F.motion_profile(f)
            sheet, e["face"] = file_sheet(f, e, a.frames, sheets_dir / f"{f.stem}.jpg")
            e["sheet"] = str(sheet) if sheet else None
        else:
            img = photo_img(f, TILE_W)
            e["face"] = float(has_face(img)) if img is not None else 0.0
        index[f.name] = e

    gone = set(index) - {f.name for f in files}
    for g in gone:
        del index[g]

    if a.transcribe:
        need = [index[f.name] for f in files if index[f.name]["kind"] == "video"
                and index[f.name]["speech"] >= 0.15 and (a.force or not index[f.name].get("text"))]
        if need:
            from faster_whisper import WhisperModel
            print(f"Transcribing {len(need)} clip(s) with speech (whisper small)...", file=sys.stderr)
            model = WhisperModel("small", device="cpu", compute_type="int8", cpu_threads=8)
            for e in need:
                segs, _ = model.transcribe(A.load_audio(d / e["file"]), language="el", beam_size=1,
                                           without_timestamps=True, condition_on_previous_text=False,
                                           hotwords=a.hotwords)
                e["text"] = " ".join(s.text.strip() for s in segs).strip()

    entries = sorted(index.values(), key=lambda e: (e.get("created") or "", e["file"]))
    out.write_text(json.dumps(entries, ensure_ascii=False, indent=1), encoding="utf-8")
    pages = overview(entries, d, sheets_dir)

    for n, e in enumerate(entries, 1):
        if e["kind"] == "photo":
            desc = "photo"
        else:
            desc = (f"{e['dur']:5.1f}s  talk {int(e['speech'] * 100):3d}%  face {int(e.get('face', 0) * 100):3d}%  "
                    f"motion {e['motion']:4.1f}  "
                    f"{len(e['scenes'])} scene cut(s)")
        lab = f"  [{', '.join(e['labels'])}]" if e.get("labels") else ""
        txt = f"  “{e['text'][:60]}”" if e.get("text") else ""
        print(f"  #{n:<3} {e['file']:<16} {e['orientation'][:4]}  {desc}{lab}{txt}")
    print(f"✓ {len(entries)} file(s) ({len(todo)} indexed now) → {out}\n  overview: "
          + " ".join(str(x) for x in pages))


if __name__ == "__main__":
    main()
