"""Shared frame helpers for the visual tools (contact_sheet.py, cut_sheet.py,
index_footage.py): probe, grab frames, detect scene changes, draw labels and
lay thumbnails out in a grid. Everything goes through ffmpeg (no PyAV), so
iPhone HEVC/HDR files work as-is (colors may look flat — fine for judging).
"""
import json
import subprocess

import cv2
import numpy as np

PHOTO_EXT = {".jpg", ".jpeg", ".png", ".heic", ".webp"}
VIDEO_EXT = {".mov", ".mp4", ".m4v", ".avi", ".mkv"}
YELLOW = (0, 208, 255)  # BGR of the #FFD000 accent
WHITE = (255, 255, 255)
FONT = cv2.FONT_HERSHEY_SIMPLEX


def probe(path):
    """{dur, w, h, fps, created, has_audio} — w/h after rotation."""
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)],
        capture_output=True, text=True)
    info = json.loads(out.stdout or "{}")
    fmt = info.get("format", {})
    tags = fmt.get("tags", {})
    v = next((s for s in info.get("streams", []) if s.get("codec_type") == "video"), {})
    w, h = int(v.get("width", 0)), int(v.get("height", 0))
    rot = 0
    for sd in v.get("side_data_list", []) or []:
        rot = int(sd.get("rotation", rot) or rot)
    rot = int(v.get("tags", {}).get("rotate", rot) or rot)
    if abs(rot) % 180 == 90:
        w, h = h, w
    num, _, den = (v.get("avg_frame_rate") or "0/1").partition("/")
    fps = float(num) / float(den or 1) if float(den or 1) else 0.0
    return {
        "dur": float(fmt.get("duration", 0) or 0),
        "w": w, "h": h, "fps": round(fps, 2),
        "created": tags.get("com.apple.quicktime.creationdate") or tags.get("creation_time"),
        "has_audio": any(s.get("codec_type") == "audio" for s in info.get("streams", [])),
    }


def grab(path, t, width=320):
    """One BGR frame at time t (s), scaled to `width`. None past the end."""
    r = subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{max(0.0, t):.3f}", "-i", str(path),
         "-frames:v", "1", "-vf", f"scale={width}:-2", "-f", "image2pipe", "-vcodec", "png", "-"],
        capture_output=True)
    if r.returncode != 0 or not r.stdout:
        return None
    return cv2.imdecode(np.frombuffer(r.stdout, np.uint8), cv2.IMREAD_COLOR)


def low_res_stream(path, fps=6, w=64):
    """(times, gray frames uint8 [n, h, w]) sampled at `fps` — for motion/scene math."""
    meta = probe(path)
    h = max(2, int(round(w * (meta["h"] or 16) / (meta["w"] or 9) / 2)) * 2)
    r = subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-an",
         "-vf", f"fps={fps},scale={w}:{h},format=gray", "-f", "rawvideo", "-"],
        capture_output=True)
    buf = np.frombuffer(r.stdout, np.uint8)
    n = len(buf) // (w * h)
    frames = buf[: n * w * h].reshape(n, h, w)
    return np.arange(n) / fps, frames


def frame_diff(a, b):
    """0..100 mean absolute difference of two images (any size / channels)."""
    if a is None or b is None:
        return None
    ga = cv2.cvtColor(a, cv2.COLOR_BGR2GRAY) if a.ndim == 3 else a
    gb = cv2.cvtColor(b, cv2.COLOR_BGR2GRAY) if b.ndim == 3 else b
    if ga.shape != gb.shape:
        gb = cv2.resize(gb, (ga.shape[1], ga.shape[0]))
    ga = cv2.resize(ga, (64, max(2, 64 * ga.shape[0] // ga.shape[1])))
    gb = cv2.resize(gb, (ga.shape[1], ga.shape[0]))
    return round(float(np.abs(ga.astype(np.int16) - gb.astype(np.int16)).mean()) / 2.55, 1)


def scene_changes(path, threshold=12.0, min_gap=1.0, fps=6):
    return motion_profile(path, threshold, min_gap, fps)[0]


def motion_profile(path, threshold=12.0, min_gap=1.0, fps=6):
    """[t] where the picture jumps (hard cut / whip pan / new subject).

    Score = mean abs diff of consecutive low-res frames (0..100); a change is a
    local peak above `threshold` that is also 2.5x the median motion (so a
    handheld walk with constant motion isn't one long "scene change").
    motion_profile() also returns the mean motion (0..100) from the same decode."""
    ts, fr = low_res_stream(path, fps=fps)
    if len(fr) < 3:
        return [], 0.0
    d = np.abs(np.diff(fr.astype(np.int16), axis=0)).mean(axis=(1, 2)) / 2.55
    base = float(np.median(d))
    out = []
    for i in range(1, len(d) - 1):
        if d[i] >= threshold and d[i] >= 2.5 * base and d[i] >= d[i - 1] and d[i] >= d[i + 1]:
            t = float(ts[i + 1])
            if not out or t - out[-1] >= min_gap:
                out.append(round(t, 2))
    return out, round(float(d.mean()), 1)


_FONT_PATHS = ["/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
               "/System/Library/Fonts/Helvetica.ttc", "/Library/Fonts/Arial Unicode.ttf"]
_fonts = {}


def _font(px):
    if px not in _fonts:
        from PIL import ImageFont
        for fp in _FONT_PATHS:
            try:
                _fonts[px] = ImageFont.truetype(fp, px)
                break
            except OSError:
                continue
        else:
            _fonts[px] = ImageFont.load_default()
    return _fonts[px]


def put_text(img, text, org, scale=0.5, color=WHITE, thick=1):
    """Draw `text` (any script, Greek included) in place; org = baseline-left
    like cv2.putText. scale 0.5 ≈ 16 px."""
    from PIL import Image, ImageDraw
    px = max(10, int(32 * scale))
    x, y = org
    pil = Image.fromarray(img[:, :, ::-1])
    d = ImageDraw.Draw(pil)
    rgb = tuple(int(c) for c in color[::-1])
    d.text((x, y - px), text, font=_font(px), fill=rgb, stroke_width=2, stroke_fill=(0, 0, 0))
    img[:] = np.asarray(pil)[:, :, ::-1]


def labeled(img, top=None, bottom=None, color=YELLOW, bar=26):
    """img with a black label bar under it (bottom text) and text over its top."""
    h, w = img.shape[:2]
    canvas = np.zeros((h + bar, w, 3), np.uint8)
    canvas[:h] = img
    if top:
        put_text(canvas, top, (6, 18), 0.5, WHITE)
    if bottom:
        put_text(canvas, bottom, (6, h + bar - 8), 0.5, color)
    return canvas


def blank(w, h):
    img = np.full((h, w, 3), 40, np.uint8)
    put_text(img, "n/a", (w // 2 - 15, h // 2), 0.6, WHITE)
    return img


def grid(tiles, cols, pad=4, bg=20):
    """Lay equally sized tiles out row by row."""
    if not tiles:
        return None
    th, tw = tiles[0].shape[:2]
    rows = (len(tiles) + cols - 1) // cols
    cols = min(cols, len(tiles))
    sheet = np.full((rows * th + (rows + 1) * pad, cols * tw + (cols + 1) * pad, 3), bg, np.uint8)
    for i, t in enumerate(tiles):
        r, c = divmod(i, cols)
        if t.shape[:2] != (th, tw):
            t = cv2.resize(t, (tw, th))
        y, x = pad + r * (th + pad), pad + c * (tw + pad)
        sheet[y:y + th, x:x + tw] = t
    return sheet


def vstack(rows, pad=6, bg=20):
    w = max(r.shape[1] for r in rows)
    out = [np.pad(r, ((0, 0), (0, w - r.shape[1]), (0, 0)), constant_values=bg) for r in rows]
    sep = np.full((pad, w, 3), bg, np.uint8)
    res = [out[0]]
    for r in out[1:]:
        res += [sep, r]
    return np.vstack(res)


def hstack(tiles, pad=4, bg=20):
    h = max(t.shape[0] for t in tiles)
    out = [np.pad(t, ((0, h - t.shape[0]), (0, 0), (0, 0)), constant_values=bg) for t in tiles]
    sep = np.full((h, pad, 3), bg, np.uint8)
    res = [out[0]]
    for t in out[1:]:
        res += [sep, t]
    return np.hstack(res)
