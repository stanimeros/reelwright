#!/usr/bin/env python3
"""
track_object.py — follow ONE small moving object (a drone, a ball, a pet) through footage from a locked-off
camera, so a composition can zoom in and keep it in frame (kit <TrackShot>).

  tools/video/track_object.py <video> --from 12.5 --to 18 --start 0.50,0.76 --out track.json
      [--ignore 0.6,0.6,1,1 ...] [--jump 0.12] [--smooth 0.35] [--sheet track.jpg]

  --start X,Y     where the object is at --from (0..1 of the frame; read it off a contact_sheet.py)
  --ignore BOX    x0,y0,x1,y1 (0..1) where other things move (hands, a phone); repeatable
  --jump          furthest the object may move between two samples (share of the frame's height)

Output: {"src", "from", "to", "points": [[t, x, y], …]} — t in source seconds, x/y 0..1, smoothed.
--sheet: frames with the found point circled — open it, a tracker can latch on to a shadow.

How: the median of the frames around the range is the empty room; per sample (15/s) the pixels that differ from
it form blobs, and the blob nearest to the last position (within --jump) is the object. While it is out of sight
(off-frame, behind something) the last position is held and the reach grows, so it is picked up again when it
comes back. Needs a still camera: handheld footage moves the whole background.
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

import _venv  # noqa: F401  (re-exec under .venv)
import _heavy  # noqa: E402
import cv2
import numpy as np

from _frames import probe

FPS, W = 15, 360


def frames(path, a, b, h, fps=FPS):
    r = subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{a:.3f}", "-t", f"{b - a:.3f}", "-i", str(path),
         "-vf", f"fps={fps},scale={W}:{h}", "-pix_fmt", "bgr24", "-f", "rawvideo", "-"], capture_output=True)
    if r.returncode:
        sys.exit(r.stderr.decode()[:400])
    return np.frombuffer(r.stdout, np.uint8).reshape(-1, h, W, 3)


def floats(s):
    return [float(v) for v in s.split(",")]


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("video", type=Path)
    p.add_argument("--from", dest="a", type=float, default=0)
    p.add_argument("--to", dest="b", type=float)
    p.add_argument("--start", type=floats, required=True, metavar="X,Y")
    p.add_argument("--ignore", type=floats, action="append", default=[], metavar="X0,Y0,X1,Y1")
    p.add_argument("--jump", type=float, default=0.12)
    p.add_argument("--smooth", type=float, default=0.35, help="smoothing window, seconds")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--sheet", type=Path)
    o = p.parse_args()
    _heavy.heavy()  # one heavy job at a time on this machine
    meta = probe(o.video)
    b = min(o.b or meta["dur"], meta["dur"])
    h = int(round(W * meta["h"] / meta["w"] / 2)) * 2
    fr = frames(o.video, o.a, b, h)
    room = frames(o.video, max(0, o.a - 15), min(meta["dur"], b + 15), h, fps=2)
    bg = cv2.GaussianBlur(np.median(room, axis=0).astype(np.uint8), (5, 5), 0)
    mask = np.ones((h, W), np.uint8)
    for x0, y0, x1, y1 in o.ignore:
        mask[int(y0 * h):int(y1 * h), int(x0 * W):int(x1 * W)] = 0

    pos = np.array([o.start[0] * W, o.start[1] * h])
    pts, found, lost = [], 0, 0
    for i, f in enumerate(fr):
        diff = cv2.absdiff(cv2.GaussianBlur(f, (5, 5), 0), bg).max(axis=2)
        on = cv2.morphologyEx(((diff > 28) * mask).astype(np.uint8), cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
        n, _, st, c = cv2.connectedComponentsWithStats(on)
        reach = o.jump * h * (1 + lost * 0.5)
        best = None
        for k in range(1, n):
            area = st[k, cv2.CC_STAT_AREA]
            d = np.hypot(*(c[k] - pos))
            if area < 12 or area > 0.03 * W * h or d > reach:
                continue
            score = d - min(area, 400) * 0.05  # near first, bigger breaks ties (a shadow is fainter/smaller)
            if best is None or score < best[0]:
                best = (score, c[k])
        if best is not None:
            pos, found, lost = best[1], found + 1, 0
        else:
            lost += 1
        pts.append([o.a + i / FPS, pos[0] / W, pos[1] / h])
    if not pts:
        sys.exit("no frames in the range")
    arr = np.array(pts)
    k = max(1, int(o.smooth * FPS) | 1)
    if k > 1 and len(arr) > k:
        win = np.hanning(k + 2)[1:-1]
        win /= win.sum()
        for col in (1, 2):
            arr[:, col] = np.convolve(np.pad(arr[:, col], k // 2, mode="edge"), win, mode="valid")
    o.out.parent.mkdir(parents=True, exist_ok=True)
    o.out.write_text(json.dumps({"src": o.video.stem, "from": o.a, "to": b,
                                 "points": [[round(t, 3), round(x, 4), round(y, 4)] for t, x, y in arr]}))
    if o.sheet:
        tiles = []
        for i in np.linspace(0, len(fr) - 1, min(24, len(fr))).astype(int):
            im = fr[i].copy()
            cv2.circle(im, (int(arr[i, 1] * W), int(arr[i, 2] * h)), 22, (0, 208, 255), 2)
            cv2.putText(im, f"{arr[i, 0]:.2f}", (6, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 255), 2)
            tiles.append(cv2.resize(im, (180, h // 2)))
        while len(tiles) % 8:
            tiles.append(np.zeros_like(tiles[0]))
        cv2.imwrite(str(o.sheet), np.vstack([np.hstack(tiles[r:r + 8]) for r in range(0, len(tiles), 8)]))
    print(f"✓ {found}/{len(fr)} samples on the object → {o.out}")


if __name__ == "__main__":
    main()
