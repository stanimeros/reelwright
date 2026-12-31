#!/usr/bin/env python3
"""
cut_out.py — cut the FOREGROUND (person, desk, chair…) out of a locked-off shot, so graphics can pass BEHIND it.

  tools/video/cut_out.py <video> --start 178.7 --seconds 17.8 --shapes shapes.json --out <media>/desk_fg.webm [--sheet s.jpg]

Writes a transparent VP9 .webm of just the foreground, frame for frame the same range. In Remotion:
  <OffthreadVideo src={shot} startFrom=…/>  {things behind}  <OffthreadVideo transparent src={desk_fg}/>  {things in front}
Give both videos the same filter and transform.

shapes.json (source pixels, clockwise points; read them off a frame with a grid):
  { "static": [[[x,y],…], …],     things that never move: hard polygons (monitor, desk, chair)
    "moving": [[x,y],…],          rough outline of the person in the FIRST frame
    "roi": [x0, y0, x1, y1] }     area the person can reach; smaller = faster
How: static polygons are used as they are; the person is re-cut every frame with GrabCut (colour + edges), starting from the
previous frame's cut, then smoothed over 3 frames. Needs a still camera and a person that differs from the wall.
Always open the --sheet (foreground on magenta).
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

import _venv  # noqa: F401
import cv2
import numpy as np

from _heavy import heavy

SCALE = 0.5  # GrabCut works at half size; the edge is feathered anyway


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("video", type=Path)
    p.add_argument("--start", type=float, default=0)
    p.add_argument("--seconds", type=float, required=True)
    p.add_argument("--shapes", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--sheet", type=Path)
    a = p.parse_args()
    if not a.video.exists():
        sys.exit(f"✗ no such file: {a.video}")
    heavy()
    sh = json.loads(a.shapes.read_text())
    info = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height,r_frame_rate",
                           "-of", "csv=p=0", str(a.video)], capture_output=True, text=True, check=True).stdout.strip().split(",")
    W, H, fps = int(info[0]), int(info[1]), info[2]
    num, den = map(int, fps.split("/"))
    n = round(a.seconds * num / den)
    static = np.zeros((H, W), np.uint8)
    for poly in sh["static"]:
        cv2.fillPoly(static, [np.array(poly, np.int32)], 255)
    x0, y0, x1, y1 = sh["roi"]
    size = (round((x1 - x0) * SCALE), round((y1 - y0) * SCALE))
    seed = np.zeros((H, W), np.uint8)
    cv2.fillPoly(seed, [np.array(sh["moving"], np.int32)], 255)
    prev = (cv2.resize(seed[y0:y1, x0:x1], size) > 127).astype(np.uint8)
    fixed = cv2.resize(static[y0:y1, x0:x1], size) > 127

    half = den / num / 2  # half a frame early, so the first frame out is the one the player shows at --start
    dec = subprocess.Popen(["ffmpeg", "-v", "error", "-ss", f"{max(0, a.start - half):.5f}", "-i", str(a.video), "-frames:v", str(n),
                            "-f", "rawvideo", "-pix_fmt", "bgr24", "-"], stdout=subprocess.PIPE)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    enc = subprocess.Popen(["ffmpeg", "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgra", "-s", f"{W}x{H}", "-r", fps, "-i", "-",
                            "-vf", "scale=out_color_matrix=bt709:out_range=tv", "-c:v", "libvpx-vp9", "-pix_fmt", "yuva420p", "-crf", "24", "-b:v", "0",
                            "-g", str(round(num / den / 2)), "-deadline", "realtime", "-cpu-used", "6", "-row-mt", "1", "-threads", "6",
                            "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709", "-color_range", "tv", str(a.out)],
                           stdin=subprocess.PIPE)
    k = lambda r: cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))
    smooth, shots, i = None, [], 0
    while True:
        buf = dec.stdout.read(W * H * 3)
        if len(buf) < W * H * 3:
            break
        f = np.frombuffer(buf, np.uint8).reshape(H, W, 3)
        roi = cv2.resize(f[y0:y1, x0:x1], size, interpolation=cv2.INTER_AREA)
        reach = 14 if i else 9
        m = np.full(prev.shape, cv2.GC_BGD, np.uint8)
        m[cv2.dilate(prev, k(reach)) > 0] = cv2.GC_PR_BGD
        m[prev > 0] = cv2.GC_PR_FGD
        m[cv2.erode(prev, k(reach)) > 0] = cv2.GC_FGD
        m[fixed] = cv2.GC_FGD
        cv2.grabCut(roi, m, None, np.zeros((1, 65)), np.zeros((1, 65)), 2 if i else 6, cv2.GC_INIT_WITH_MASK)
        cut = ((m == cv2.GC_FGD) | (m == cv2.GC_PR_FGD)).astype(np.uint8)
        cut = cv2.morphologyEx(cv2.morphologyEx(cut, cv2.MORPH_OPEN, k(2)), cv2.MORPH_CLOSE, k(3))
        count, lab, stats, _ = cv2.connectedComponentsWithStats(cut)
        if count > 2:  # only the biggest piece is the person
            cut = (lab == 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))).astype(np.uint8)
        prev = cut
        smooth = cut.astype(np.float32) if smooth is None else 0.6 * cut + 0.4 * smooth
        alpha = static.astype(np.float32) / 255
        alpha[y0:y1, x0:x1] = np.maximum(alpha[y0:y1, x0:x1], cv2.resize(cv2.GaussianBlur(smooth, (0, 0), 1.0), (x1 - x0, y1 - y0), interpolation=cv2.INTER_CUBIC))
        alpha = cv2.GaussianBlur(np.clip(alpha, 0, 1), (0, 0), 1.3)
        alpha = np.clip((alpha - 0.3) / 0.6, 0, 1)  # pulls the edge in: no bright rim of wall
        enc.stdin.write(np.dstack([f, (alpha * 255).astype(np.uint8)]).tobytes())
        if a.sheet and i % max(1, n // 10) == 0:
            al = alpha[..., None]
            shots.append(cv2.resize((f * al + np.array([255, 0, 255]) * (1 - al)).astype(np.uint8)[max(0, y0 - 60):y1 + 60, :min(W, 2 * x1)], None, fx=0.45, fy=0.45))
        i += 1
    enc.stdin.close()
    if enc.wait() or dec.wait() or i < n:
        sys.exit(f"✗ failed after {i} of {n} frames")
    if shots:
        shots += [np.zeros_like(shots[0])] * (-len(shots) % 4)
        cv2.imwrite(str(a.sheet), np.vstack([np.hstack(shots[j:j + 4]) for j in range(0, len(shots), 4)]))
    print(f"✓ {a.out}  {i} frames at {num / den:g} fps")


if __name__ == "__main__":
    main()
