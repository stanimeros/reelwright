#!/usr/bin/env python3
"""
cut_sheet.py — one image per page of cut candidates so the agent can SEE where
a jump cut is clean: for every candidate, the frames around it, the words on
both sides and the voice envelope with the cut range shaded.

  tools/video/cut_sheet.py <media> [--words <transcripts.json|subs.json>]
      [--cuts "2.40-3.10,7.5,9.2-9.8"] [--min 0.6] [--pad 0.08]
      [--per-page 4] [--out <dir or sheet.jpg>] [--json <cuts.json>]

Candidates: the padded pauses from find_pauses.py (default), or --cuts: ranges
"a-b" (cut a..b out) and points "t" (a hard cut at t, e.g. a take's to/from).

Each row:
  [before]  frame 0.25 s before the cut start
  [OUT]     last frame kept before the cut (cut start)
  [IN]      first frame after the cut (cut end)
  [after]   frame 0.25 s after the cut end
  + envelope strip ±1.2 s: grey = level, yellow = voice, red = removed range,
    word boundaries with the words, "…prev word | next word…" in the header
  + jump = 0..100 picture difference OUT→IN (for a point cut: "motion",
    the change across that frame — low = a calm moment to cut) (≲ 4 invisible, 4–10 a visible
    but fine jump cut, ≳ 10 head moved a lot / blink / looked away → pick
    another pause, or hide it with a zoom punch-in)

Output: <media stem>_cuts_p1.jpg, _p2.jpg ... (next to the media unless --out),
plus a JSON list [{n, start, end, dur, jump, prev, next}] (--json, or printed).
Open the JPGs and decide — the numbers alone don't show a blink.
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _venv  # noqa: E402,F401
import cv2  # noqa: E402
import numpy as np  # noqa: E402

import _audio as A  # noqa: E402
import _frames as F  # noqa: E402
from find_pauses import pauses  # noqa: E402

PREFIX_STRIP = __import__("re").compile(r"^[A-Za-z]{1,3}\d+[a-z]?_")
CTX = 1.2      # envelope window on each side of the cut (s)
NEAR = 0.25    # before/after frame offset (s)


def load_words(path, media):
    """[(word, start, end)] for `media` from transcribe.py output of either mode."""
    if not path:
        return []
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(data, list):  # --subs-out chunks / clip_subs.json / subs/<CODE>.json
        return [(w["word"], w["start"], w["end"]) for c in data for w in c.get("words", [])]
    name = Path(media).name
    stem = PREFIX_STRIP.sub("", Path(media).stem)
    for k, e in data.items():  # batch transcripts: keyed by take file name
        ks = PREFIX_STRIP.sub("", Path(k).stem)
        if k == name or ks == stem or Path(k).stem == Path(media).stem:
            return [(w["w"], w["s"], w["e"]) for w in e.get("words", [])]
    print(f"  ⚠ {media}: not in {path} — no words on the sheet", file=sys.stderr)
    return []


def parse_cuts(spec):
    out = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part[1:]:
            a, b = part.split("-", 1) if not part.startswith("-") else part[1:].split("-", 1)
            out.append({"start": float(a), "end": float(b)})
        else:
            out.append({"start": float(part), "end": float(part)})
    return out


def neighbours(words, start, end):
    prev = [w for w in words if w[2] <= start + 0.05]
    nxt = [w for w in words if w[1] >= end - 0.05]
    return (" ".join(w[0] for w in prev[-3:]), " ".join(w[0] for w in nxt[:3]))


def envelope_strip(db, lv, words, start, end, width, height=110):
    t0, t1 = start - CTX, end + CTX
    img = np.full((height, width, 3), 28, np.uint8)
    x = lambda t: int(round((t - t0) / (t1 - t0) * (width - 1)))  # noqa: E731
    xs, xe = x(start), x(end)
    if xe > xs:
        img[:, xs:xe + 1] = (40, 40, 140)
    else:
        img[:, max(0, xs - 1):xs + 2] = (60, 60, 230)
    lo, hi = lv.floor - 3, lv.peak + 3
    base = height - 22
    for px in range(width):
        t = t0 + px / (width - 1) * (t1 - t0)
        i = int(t / A.HOP)
        if 0 <= i < len(db):
            v = (db[i] - lo) / max(1e-6, hi - lo)
            hpx = int(np.clip(v, 0, 1) * (base - 4))
            col = (0, 208, 255) if db[i] >= lv.voice else (150, 150, 150)
            img[base - hpx:base, px] = col
    yv = base - int(np.clip((lv.voice - lo) / (hi - lo), 0, 1) * (base - 4))
    img[yv, ::4] = (0, 120, 160)
    free = 0  # first x where the next word label fits without overlapping
    for w, s, e in words:
        if e < t0 or s > t1:
            continue
        a, b = max(0, x(s)), min(width - 1, x(e))
        img[base + 2:base + 5, a + 1:b] = (230, 230, 230)
        if a >= free:
            F.put_text(img, w, (a, height - 3), 0.42, F.WHITE)
            free = a + int(7.5 * len(w)) + 6
    F.put_text(img, f"{t0:.1f}s", (3, 14), 0.38, (170, 170, 170))
    F.put_text(img, f"{t1:.1f}s", (width - 44, 14), 0.38, (170, 170, 170))
    return img


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("media")
    p.add_argument("--words", help="transcribe.py output: transcripts.json (batch) or a subs JSON")
    p.add_argument("--cuts", help='explicit candidates "a-b,t,..." instead of the pauses')
    p.add_argument("--min", type=float, default=0.6, help="min pause (s) when finding candidates")
    p.add_argument("--pad", type=float, default=0.08, help="voice kept on each side of a pause cut (s)")
    p.add_argument("--per-page", type=int, default=4)
    p.add_argument("--width", type=int, default=200, help="thumbnail width (px)")
    p.add_argument("--out", type=Path, help="output dir, or a .jpg path (pages get _p<N>)")
    p.add_argument("--json", type=Path, help="write the candidate list here")
    a = p.parse_args()

    media = Path(a.media)
    if not media.exists():
        sys.exit(f"error: {media} not found")
    words = load_words(a.words, media)
    cands = parse_cuts(a.cuts) if a.cuts else pauses(str(media), a.min, a.pad, 0.2)
    if not cands:
        print("no cut candidates (no pauses ≥ --min; pass --cuts to check specific points)")
        return
    db = A.file_envelope(media)
    lv = A.Levels(db)
    meta = F.probe(media)

    rows, report = [], []
    for n, c in enumerate(cands, 1):
        s, e = c["start"], c["end"]
        # OUT = last frame shown before the cut, IN = first frame after it
        shots = [("before", s - NEAR), ("OUT", max(0.0, s - 1 / 30)), ("IN", e), ("after", e + NEAR)]
        tiles, imgs = [], {}
        for label, t in shots:
            img = F.grab(media, min(t, max(0.0, meta["dur"] - 0.05)), a.width)
            imgs[label] = img
            img = img if img is not None else F.blank(a.width, int(a.width * 16 / 9))
            col = F.YELLOW if label in ("OUT", "IN") else F.WHITE
            tiles.append(F.labeled(img, bottom=f"{label} {t:.2f}s", color=col))
        jump = F.frame_diff(imgs["OUT"], imgs["IN"])
        prev, nxt = neighbours(words, s, e)
        frames = F.hstack(tiles)
        head = np.full((30, frames.shape[1], 3), 20, np.uint8)
        kind = f"cut {s:.2f}→{e:.2f}s ({e - s:.2f}s)" if e > s else f"hard cut @ {s:.2f}s"
        # a range cut: how far the picture jumps OUT→IN; a point: motion at that moment
        F.put_text(head, f"#{n}  {kind}   {'jump' if e > s else 'motion'} {jump}", (6, 21), 0.55, F.YELLOW)
        if prev or nxt:
            F.put_text(head, f"…{prev} | {nxt}…", (min(frames.shape[1] - 330, 330), 21), 0.5, F.WHITE)
        strip = envelope_strip(db, lv, words, s, e, frames.shape[1])
        rows.append(F.vstack([head, frames, strip], pad=2))
        report.append({"n": n, "start": round(s, 2), "end": round(e, 2), "dur": round(e - s, 2),
                       "jump": jump, "prev": prev, "next": nxt})

    if a.out and a.out.suffix.lower() in (".jpg", ".jpeg", ".png"):
        base, ext = a.out.with_suffix(""), a.out.suffix
    else:
        d = a.out or media.parent
        d.mkdir(parents=True, exist_ok=True)
        base, ext = d / f"{media.stem}_cuts", ".jpg"
    base.parent.mkdir(parents=True, exist_ok=True)
    pages = []
    for i in range(0, len(rows), a.per_page):
        out = Path(f"{base}_p{i // a.per_page + 1}{ext}")
        cv2.imwrite(str(out), F.vstack(rows[i:i + a.per_page], pad=14), [cv2.IMWRITE_JPEG_QUALITY, 85])
        pages.append(out)

    txt = json.dumps(report, ensure_ascii=False, indent=1)
    if a.json:
        a.json.write_text(txt, encoding="utf-8")
    else:
        print(txt)
    print(f"✓ {len(report)} candidate(s) on {len(pages)} page(s): " + " ".join(str(x) for x in pages),
          file=sys.stderr)


if __name__ == "__main__":
    main()
