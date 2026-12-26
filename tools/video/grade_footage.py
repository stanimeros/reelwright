#!/usr/bin/env python3
"""
grade_footage.py — COLOR-CORRECT talking footage: measure every take (face
exposure, backlight, clipped highlights, color cast) and write one grade per
take so they all match. The kit's GradeFilters applies it in Remotion.

  tools/video/grade_footage.py --takes <src comp dir>/takes.js --js <src comp dir>/grade.js
      [--face 0.35] [--contrast 0.18] [--sat 1.10] [--wb 0.6] [--sheet grade_sheet.jpg]
  tools/video/grade_footage.py <media files…> --js grade.js        # no takes.js: key = file stem

Inputs
  --takes   takes.js from make_takes.py: grades every code, sampling frames
            inside its from–to (media dir = the file's `const MEDIA`)
  files     or plain media files (whole clip sampled)

How it decides (per take, 6 frames at 360 px)
  face      OpenCV frontal face (median box over the frames); none found →
            the upper-middle region where a talking head sits
  face      face luma (Rec.709, sRGB) brought to --face (0.35: lifts a dark
            face but keeps it natural — 0.44+ looked washed out, 2026-10-26): first with a SHADOW
            LIFT (brightens the dark face of a backlit take, barely touches
            the bright background), only the rest with exposure (capped at
            --max-exposure, it brightens the sky too); a too-bright face gets
            negative exposure
  highlights soft knee at 0.75 so what gets brighter rolls off instead of
            clipping (what is already clipped in the file stays white)
  white bal. gray-world on the low-saturation mid-tones (walls, shirt, sky
            haze), --wb of the way to neutral, capped at ±6 % per channel
  look      --contrast (S-curve amount) and --sat (saturation), the same for
            every take — the client's look (stanimeros: contrast ~1.05, sat 1.1)

The curve (identical in src/kit/grade.jsx — keep them in sync), per channel c,
x = the sRGB value 0–1:
  v = x · gain_c · 2^exposure + shadows · 2.25 · x · (1−x)²
  v > knee → knee + (1−knee) · tanh((v−knee)/(1−knee))
  v = v + contrast · (smoothstep(v) − v)
then saturation as SVG feColorMatrix "saturate". Sampled at 33 points (the SVG
table), applied here with the same linear interpolation, so the sheet = Remotion.

Outputs
  --js      grade.js: export const GRADE = { CODE: {exposure, shadows, knee,
            contrast, sat, r, g, b, face: [x, y]} } — face = the face center in
            1080×1920 composition pixels (object-fit cover, position 50% 40%),
            for zooms that center on the face (kit TalkCamera)
  --sheet   before | after of every take, labeled with face luma before → after
            (default: grade_sheet.jpg next to --js). Open it and look.
Safe to re-run (overwrites grade.js / the sheet only; footage is never touched).
"""
import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _venv  # noqa: E402,F401
import _heavy  # noqa: E402
import cv2  # noqa: E402
import numpy as np  # noqa: E402

import _frames as F  # noqa: E402
from _paths import ROOT  # noqa: E402

TAKE_RE = re.compile(r'(?P<code>\w+):\s*\{\s*src:\s*"(?P<src>[^"]+)",\s*from:\s*(?P<from>[\d.]+),\s*to:\s*(?P<to>[\d.]+)')
MEDIA_EXT = (".mov", ".mp4", ".m4v")
COMP_W, COMP_H, POS = 1080, 1920, (0.5, 0.4)
TABLE_N = 33
KNEE = 0.75
SAMPLES = 6


# ── the curve (mirror of src/kit/grade.jsx) ──────────────────────────────────
def curve(x, p, gain):
    v = x * gain * 2.0 ** p["exposure"] + p["shadows"] * 2.25 * x * (1 - x) ** 2
    k = p["knee"]
    v = np.where(v > k, k + (1 - k) * np.tanh((v - k) / (1 - k)), v)
    v = np.clip(v, 0, 1)
    v = v + p["contrast"] * (v * v * (3 - 2 * v) - v)
    return np.clip(v, 0, 1)


def tables(p):
    xs = np.linspace(0, 1, TABLE_N)
    return [curve(xs, p, p[c]) for c in "rgb"]


def saturate_matrix(s):
    return np.array([
        [0.213 + 0.787 * s, 0.715 - 0.715 * s, 0.072 - 0.072 * s],
        [0.213 - 0.213 * s, 0.715 + 0.285 * s, 0.072 - 0.072 * s],
        [0.213 - 0.213 * s, 0.715 - 0.715 * s, 0.072 + 0.928 * s],
    ])


def apply(bgr, p):
    """The grade on a BGR uint8 image, exactly as the SVG filter computes it."""
    rgb = bgr[:, :, ::-1].astype(np.float32) / 255
    xs = np.linspace(0, 1, TABLE_N)
    out = np.stack([np.interp(rgb[:, :, i], xs, t) for i, t in enumerate(tables(p))], axis=-1)
    out = np.clip(out @ saturate_matrix(p["sat"]).T, 0, 1)
    return (out[:, :, ::-1] * 255 + 0.5).astype(np.uint8)


def luma(bgr):
    f = bgr.astype(np.float32) / 255
    return 0.2126 * f[..., 2] + 0.7152 * f[..., 1] + 0.0722 * f[..., 0]


# ── measuring ────────────────────────────────────────────────────────────────
_cascade = None


def face_box(frames):
    """Median (x, y, w, h) of the largest face per frame, in thumb pixels."""
    global _cascade
    if _cascade is None:
        _cascade = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    boxes = []
    for f in frames:
        g = cv2.cvtColor(f, cv2.COLOR_BGR2GRAY)
        found = _cascade.detectMultiScale(g, 1.1, 5, minSize=(g.shape[1] // 10, g.shape[1] // 10))
        if len(found):
            boxes.append(max(found, key=lambda b: b[2] * b[3]))
    if not boxes:
        h, w = frames[0].shape[:2]
        return (int(w * 0.35), int(h * 0.3), int(w * 0.3), int(h * 0.17)), False
    return tuple(int(v) for v in np.median(np.array(boxes), axis=0)), True


def inner(box, frac=0.6):
    x, y, w, h = box
    dx, dy = int(w * (1 - frac) / 2), int(h * (1 - frac) / 2)
    return x + dx, y + dy, w - 2 * dx, h - 2 * dy


def measure(frames):
    box, found = face_box(frames)
    x, y, w, h = inner(box)
    face_px = np.concatenate([f[y:y + h, x:x + w].reshape(-1, 3) for f in frames])
    allpx = np.concatenate([f.reshape(-1, 3) for f in frames])
    face_y = float(np.median(luma(face_px[None])))
    frame_y = float(np.median(luma(allpx[None])))
    clipped = float((allpx.max(axis=1) >= 250).mean())
    # gray world on low-saturation mid-tones
    f = allpx.astype(np.float32) / 255
    mx, mn = f.max(axis=1), f.min(axis=1)
    lum = luma(allpx[None])[0]
    sel = (lum > 0.2) & (lum < 0.85) & ((mx - mn) / np.maximum(mx, 1e-3) < 0.25)
    mean = f[sel].mean(axis=0) if sel.sum() > 500 else f.mean(axis=0)  # B, G, R
    return {"box": box, "found": found, "face_px": face_px, "face_y": face_y, "frame_y": frame_y, "clipped": clipped, "bgr_mean": mean}


def solve(m, a):
    b, g, r = m["bgr_mean"]
    cap = lambda v: float(np.clip(v, 0.94, 1.06))  # noqa: E731
    gains = {c: cap(1 + a.wb * (g / ch - 1)) for c, ch in (("r", r), ("g", g), ("b", b))}
    p = {"exposure": 0.0, "shadows": 0.0, "knee": KNEE, "contrast": a.contrast, "sat": a.sat, **gains}
    px = m["face_px"][None]

    def face_after(**kw):
        return float(np.median(luma(apply(px, {**p, **kw}))))

    def bisect(fn, lo, hi):
        for _ in range(30):
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if fn(mid) < a.face else (lo, mid)
        return (lo + hi) / 2

    # shadows first (lifts the face, leaves the bright background alone), then
    # exposure only for what the lift can't reach — capped, it moves everything
    p["shadows"] = round(bisect(lambda s: face_after(shadows=s), 0.0, a.max_shadows), 3)
    if face_after() < a.face - 0.005:
        p["exposure"] = round(bisect(lambda e: face_after(exposure=e), 0.0, a.max_exposure), 3)
    elif face_after() > a.face + 0.005:  # face already bright: pull exposure down
        p["exposure"] = round(bisect(lambda e: face_after(exposure=e), -1.0, 0.0), 3)
    return p, face_after()


def to_comp(box, thumb_w, thumb_h, src_w, src_h):
    """Face center (thumb px) → composition px under object-fit cover + POS."""
    cx, cy = (box[0] + box[2] / 2) / thumb_w * src_w, (box[1] + box[3] / 2) / thumb_h * src_h
    s = max(COMP_W / src_w, COMP_H / src_h)
    ox, oy = (COMP_W - src_w * s) * POS[0], (COMP_H - src_h * s) * POS[1]
    return [round(cx * s + ox), round(cy * s + oy)]


def takes_from_js(path):
    text = path.read_text()
    m = re.search(r'const MEDIA\s*=\s*"([^"]+)"', text)
    if not m:
        sys.exit(f"error: no `const MEDIA = \"…\"` in {path}")
    media = ROOT / "public" / m.group(1)
    out = []
    for t in TAKE_RE.finditer(text):
        clip = next((p for p in sorted(media.glob(f"{t['src']}.*")) if p.suffix.lower() in MEDIA_EXT), None)
        if clip is None:
            print(f"  ! {t['code']}: {t['src']} not in {media} — skipped")
            continue
        out.append((t["code"], clip, float(t["from"]), float(t["to"])))
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("files", nargs="*", type=Path)
    p.add_argument("--takes", type=Path, help="takes.js (grade every code in it)")
    p.add_argument("--js", type=Path, required=True, help="output grade.js")
    p.add_argument("--face", type=float, default=0.35, help="target face luma 0–1 (default 0.35)")
    p.add_argument("--max-shadows", type=float, default=0.5, help="shadow lift cap (default 0.5)")
    p.add_argument("--max-exposure", type=float, default=0.35, help="exposure cap in stops (default 0.35)")
    p.add_argument("--contrast", type=float, default=0.18, help="S-curve amount 0–1 (default 0.18)")
    p.add_argument("--sat", type=float, default=1.10, help="saturation (default 1.10)")
    p.add_argument("--wb", type=float, default=0.6, help="white balance strength 0–1 (default 0.6)")
    p.add_argument("--sheet", type=Path, help="before/after sheet (default grade_sheet.jpg next to --js)")
    a = p.parse_args()
    _heavy.heavy()  # one heavy job at a time on this machine

    if a.takes:
        items = takes_from_js(a.takes)
    else:
        items = []
        for f in a.files:
            if not f.exists():
                sys.exit(f"error: {f} not found")
            items.append((f.stem, f, 0.0, F.probe(f)["dur"]))
    if not items:
        sys.exit("error: nothing to grade (give --takes or media files)")

    grades, rows = {}, []
    for code, clip, t0, t1 in items:
        meta = F.probe(clip)
        times = np.linspace(t0 + 0.1, max(t0 + 0.1, t1 - 0.1), SAMPLES)
        frames = [fr for fr in (F.grab(clip, t, 360) for t in times) if fr is not None]
        if not frames:
            print(f"  ! {code}: no frames — skipped")
            continue
        m = measure(frames)
        g, after = solve(m, a)
        th, tw = frames[0].shape[:2]
        g["face"] = to_comp(m["box"], tw, th, meta["w"] or tw, meta["h"] or th)
        grades[code] = g
        note = "" if m["found"] else " (no face found: center region)"
        print(f"  {code:6s} face {m['face_y']:.2f} → {after:.2f}  frame {m['frame_y']:.2f}  clipped {m['clipped'] * 100:4.1f}%  "
              f"exp {g['exposure']:+.2f}  shadows {g['shadows']:.2f}  rgb {g['r']:.3f}/{g['g']:.3f}/{g['b']:.3f}{note}")
        mid = frames[len(frames) // 2]
        x, y, w, h = m["box"]
        before = mid.copy()
        cv2.rectangle(before, (x, y), (x + w, y + h), F.YELLOW, 1)
        rows.append(F.hstack([F.labeled(before, code, f"before · face {m['face_y']:.2f}"),
                              F.labeled(apply(mid, g), code, f"after · face {after:.2f}")]))

    a.js.parent.mkdir(parents=True, exist_ok=True)
    body = ",\n".join(f"  {c}: {json.dumps({k: (round(v, 4) if isinstance(v, float) else v) for k, v in g.items()})}" for c, g in grades.items())
    a.js.write_text(
        "// Per-take color grade — generated by tools/video/grade_footage.py (re-run it, don't hand-edit;\n"
        f"// target face {a.face}, contrast {a.contrast}, sat {a.sat}, wb {a.wb}). Applied by kit GradeFilters /\n"
        "// makeCutawayReel({ grades: GRADE }). face = face center in composition px (for TalkCamera zooms).\n"
        f"export const GRADE = {{\n{body},\n}};\n")
    sheet = a.sheet or a.js.with_name("grade_sheet.jpg")
    pairs = [F.grid(rows[i:i + 3], 3) for i in range(0, len(rows), 3)]
    cv2.imwrite(str(sheet), F.vstack(pairs), [cv2.IMWRITE_JPEG_QUALITY, 85])
    print(f"✓ {len(grades)} takes graded → {a.js}  ·  sheet {sheet}")


if __name__ == "__main__":
    main()
