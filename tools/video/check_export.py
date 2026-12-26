#!/usr/bin/env python3
"""
check_export.py — pre-publish QA of a rendered reel: WARN about anything that
would get covered, sound bad or look broken once it's on Instagram / TikTok /
Meta ads. render.py runs it on every export; run it yourself on any mp4.

  tools/video/check_export.py <video.mp4> [--platform ig|tiktok|meta|all]
      [--every 0.5] [--strict] [--json report.json] [--sheet sheet.jpg]
  tools/video/check_export.py <still.png|dir of stills> ...   # layout only, before rendering
      (stills from render_frames.py / npx remotion still, full 1080×1920)

Checks
  layout  text (any language — Apple Vision text boxes, sampled every --every s)
          inside a platform's UI zones: top bar, bottom caption/username area,
          right-hand button column; text hugging the side edges
  audio   integrated loudness (target −14 LUFS for social, warn outside −17…−11),
          true peak (> −1 dBTP clips after the platform's transcode), clipped
          samples, no audio, dead air at the start (> 0.4 s) or mid-video (> 1.5 s)
  video   not 1080×1920 / 9:16, fps not 30 or 60 (footage keeps its original rate), not H.264 + yuv420p, duration outside
          3–90 s, black frames (outside the final fade), frozen picture > 1 s,
          black first frame (bad thumbnail)

Text that is part of the footage (shop signs, screens) is flagged too — judge
those on the sheet; overlays you added (titles, labels, CTAs) must be moved.

Output: one line per finding (WARN/INFO) + a sheet image of the frames with
text in UI zones (zones shaded, offending boxes red) — open it. Exit 0, or 1
with --strict when there is any WARN. Zones are approximate 2026 app layouts
in 1080×1920 px; edit ZONES below if the apps change.
"""
import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _venv  # noqa: E402,F401
import _heavy  # noqa: E402
import cv2  # noqa: E402
import numpy as np  # noqa: E402

import _frames as F  # noqa: E402

W, H = 1080, 1920
# (x0, y0, x1, y1) in 1080×1920 px — what each app draws over the video.
# Consolidated from published safe-zone guides (2025-26): hopperhq.com/blog/instagram-reel-size,
# postiz.com/blog/tiktok-video-size-ratio, adnova.ai/blogs/meta-ad-safe-zones-guide.
# The action rail (like/comment/share) sits on the lower part of the right edge.
ZONES = {
    "ig": {  # Instagram Reels (organic): handle/audio bar on top, caption + actions below
        "top bar": (0, 0, W, 250),
        "caption/username": (0, H - 380, W, H),
        "buttons": (W - 140, 900, W, H - 380),
    },
    "tiktok": {  # 880×1220 safe: 220 top, 480 bottom, 60 left, 140 right
        "top tabs": (0, 0, W, 220),
        "caption/username": (0, H - 480, W, H),
        "buttons": (W - 140, 700, W, H - 480),
        "left margin": (0, 220, 60, H - 480),
    },
    "meta": {  # Meta Reels ads (the tightest placement): 14 % top, 35 % bottom, 6 % sides
        "top 14% (profile/Sponsored)": (0, 0, W, 269),
        "bottom 35% (caption/CTA)": (0, H - 672, W, H),
        "left 6%": (0, 269, 65, H - 672),
        "right 6%": (W - 65, 269, W, H - 672),
    },
}
EDGE = 40          # px from the side edges (any platform: phones crop the sides)
OVERLAP = 0.3      # share of a text box inside a zone that counts as "in" it


def ffprobe(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
                         capture_output=True, text=True).stdout
    return json.loads(out or "{}")


def ff_filter(path, af=None, vf=None, extra=()):
    """Run an analysis filter, return ffmpeg's stderr."""
    cmd = ["ffmpeg", "-nostdin", "-hide_banner", "-nostats", "-i", str(path), *extra]
    if af:
        cmd += ["-af", af]
    if vf:
        cmd += ["-vf", vf]
    if af and not vf:
        cmd += ["-vn"]
    if vf and not af:
        cmd += ["-an"]
    cmd += ["-f", "null", "-"]
    return subprocess.run(cmd, capture_output=True, text=True).stderr


def check_video(path, info, warn):
    v = next((s for s in info.get("streams", []) if s.get("codec_type") == "video"), None)
    if not v:
        warn("WARN", "video", "no video stream")
        return 0.0
    w, h = int(v.get("width", 0)), int(v.get("height", 0))
    num, _, den = (v.get("avg_frame_rate") or "0/1").partition("/")
    fps = float(num) / float(den or 1) if float(den or 1) else 0
    dur = float(info.get("format", {}).get("duration", 0) or 0)
    if (w, h) != (W, H):
        warn("WARN" if abs(w / max(h, 1) - 9 / 16) > 0.01 else "INFO", "video", f"{w}×{h} (expected 1080×1920 9:16)")
    if min(abs(fps - 30), abs(fps - 60)) > 0.05:
        warn("INFO", "video", f"{fps:.2f} fps (compositions are 30, or 60 when the footage is)")
    if v.get("codec_name") != "h264" or v.get("pix_fmt") not in ("yuv420p", "yuvj420p"):
        warn("WARN", "video", f"{v.get('codec_name')}/{v.get('pix_fmt')} — upload as H.264 yuv420p")
    if not 3 <= dur <= 90:
        warn("WARN", "video", f"duration {dur:.1f}s (reels/ads: 3–90 s)")
    err = ff_filter(path, vf="blackdetect=d=0.1:pic_th=0.98:pix_th=0.06,freezedetect=n=-55dB:d=1.0")
    for m in re.finditer(r"black_start:([\d.]+) black_end:([\d.]+)", err):
        s, e = float(m.group(1)), float(m.group(2))
        if s < 0.05:
            warn("WARN", "video", f"black first frame(s) 0–{e:.2f}s — the thumbnail/first impression is black")
        elif e < dur - 0.7:  # the final fade-out is expected
            warn("WARN", "video", f"black frames {s:.2f}–{e:.2f}s (missing media? buffering?)")
    for m in re.finditer(r"freeze_start: ([\d.]+).*?freeze_end: ([\d.]+)", err, re.S):
        s, e = float(m.group(1)), float(m.group(2))
        if e < dur - 0.7:
            warn("WARN", "video", f"frozen picture {s:.2f}–{e:.2f}s ({e - s:.1f}s) — stalled video or a too-long still")
    return dur


def check_audio(path, info, dur, warn):
    if not any(s.get("codec_type") == "audio" for s in info.get("streams", [])):
        warn("WARN", "audio", "no audio stream")
        return
    err = ff_filter(path, af="ebur128=peak=true")
    summary = err[err.rfind("Summary:"):]
    i = re.search(r"I:\s+(-?[\d.]+) LUFS", summary)
    tp = re.search(r"Peak:\s+(-?[\d.]+) dBFS", summary)
    lra = re.search(r"LRA:\s+([\d.]+) LU", summary)
    if i:
        lufs = float(i.group(1))
        if lufs < -17:
            warn("WARN", "audio", f"quiet: {lufs:.1f} LUFS integrated (social target ≈ −14) — render.py (loudnorm on by default) or normalize_audio.py <mp4> --lufs -14 --tp -1.5")
        elif lufs > -11:
            warn("WARN", "audio", f"loud: {lufs:.1f} LUFS integrated (social target ≈ −14) — render.py (loudnorm on by default) or normalize_audio.py <mp4> --lufs -14 --tp -1.5")
        else:
            warn("OK", "audio", f"{lufs:.1f} LUFS integrated")
    if tp and float(tp.group(1)) > -1.0:
        warn("WARN", "audio", f"true peak {float(tp.group(1)):.1f} dBTP (> −1) — will clip after transcode; --loudnorm limits it")
    if lra and float(lra.group(1)) > 12:
        warn("INFO", "audio", f"loudness range {float(lra.group(1)):.0f} LU — big jumps between quiet and loud parts")
    st = ff_filter(path, af="astats=metadata=0:reset=0")
    clipped = sum(int(x) for x in re.findall(r"Number of (?:clipped|Peak count)[^:]*:\s*(\d+)", st)[:1])
    peak = re.findall(r"Peak level dB:\s*(-?[\d.]+|-inf)", st)
    if peak and peak[-1] != "-inf" and float(peak[-1]) >= -0.1 and clipped:
        warn("WARN", "audio", f"clipping: peak {float(peak[-1]):.2f} dBFS")
    sil = ff_filter(path, af="silencedetect=n=-45dB:d=0.4")
    starts = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", sil)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", sil)]
    for k, s in enumerate(starts):
        e = ends[k] if k < len(ends) else dur
        if s <= 0.05:
            warn("WARN", "audio", f"dead air at the start 0–{e:.2f}s — the hook should speak immediately")
        elif e - s > 1.5 and e < dur - 0.3:
            warn("WARN", "audio", f"silence {s:.2f}–{e:.2f}s ({e - s:.1f}s) mid-video")


def family(zone):
    z = zone.lower()
    if z.startswith("top"):
        return "top"
    if "caption" in z or "bottom" in z:
        return "bottom"
    if "button" in z or z.startswith("right"):
        return "right"
    return "left" if z.startswith("left") else z


def check_layout(path, dur, platforms, every, warn, sheet_out, min_px=28, stills=None):
    try:
        from _ocr import text_boxes
    except ImportError:
        warn("INFO", "layout", "Apple Vision OCR unavailable (pyobjc Vision/Quartz missing — bash tools/video/setup_env.sh) — text-zone check skipped")
        return
    hits = []  # (t, platform, zone, text, box)
    with tempfile.TemporaryDirectory() as tmp:
        if stills:
            frames = []
            for i, st in enumerate(stills):  # normalize to 1080×1920 so zones apply
                img = cv2.imread(str(st))
                if img is not None:
                    frames.append(Path(tmp) / f"s_{i:04d}.jpg")
                    cv2.imwrite(str(frames[-1]), cv2.resize(img, (W, H)))
            labels = {str(f): Path(stills[i]).stem for i, f in enumerate(frames)}
        else:
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-vf", f"fps=1/{every},scale={W}:{H}",
                            "-q:v", "3", f"{tmp}/f_%04d.jpg"], check=True)
            frames = sorted(Path(tmp).glob("f_*.jpg"))
        times = {str(f): (i + 0.5) * every for i, f in enumerate(frames)}
        boxes = {}
        for p, items in text_boxes(frames).items():
            for text, conf, x, y, w, h in items:
                if conf < 0.3 or len(text.strip()) < 2:
                    continue
                bx = (x * W, y * H, (x + w) * W, (y + h) * H)
                boxes.setdefault(p, []).append((text.strip(), bx))
        flagged, small = {}, 0
        for p, items in boxes.items():
            t = times[p]
            for text, (x0, y0, x1, y1) in items:
                if y1 - y0 < min_px:  # tiny UI text inside screenshots/mockups — not a caption
                    small += 1
                    continue
                area = max(1.0, (x1 - x0) * (y1 - y0))
                for plat in platforms:
                    for zname, (zx0, zy0, zx1, zy1) in ZONES[plat].items():
                        ix = max(0, min(x1, zx1) - max(x0, zx0))
                        iy = max(0, min(y1, zy1) - max(y0, zy0))
                        if ix * iy / area >= OVERLAP:
                            hits.append((t, family(zname), plat, text))
                            flagged.setdefault(p, []).append((x0, y0, x1, y1))
                if x0 < EDGE or x1 > W - EDGE:
                    hits.append((t, "side edge", "all", text))
                    flagged.setdefault(p, []).append((x0, y0, x1, y1))
        # one finding per zone family per continuous time range, platforms + texts merged
        groups, last = [], {}
        for t, fam, plat, text in sorted(hits):
            g = last.get(fam)
            if not (g and t - g["end"] <= every * 1.5):
                g = last[fam] = {"start": t, "end": t, "fam": fam, "plats": set(), "texts": []}
                groups.append(g)
            g["end"] = t
            g["plats"].add(plat)
            if text not in g["texts"]:
                g["texts"].append(text)
        for g in groups:
            span = f"{g['start']:.1f}s" if g["end"] == g["start"] else f"{g['start']:.1f}–{g['end']:.1f}s"
            if stills:
                span = "still " + ", ".join(lbl for f, lbl in labels.items() if g["start"] <= times[f] <= g["end"])
            texts = ", ".join(f"“{x[:28]}”" for x in g["texts"][:3]) + (" …" if len(g["texts"]) > 3 else "")
            plats = "/".join(sorted(g["plats"]))
            warn("WARN", "layout", f"{span}  text in {g['fam']} zone ({plats}): {texts}")
        if small:
            warn("INFO", "layout", f"{small} small text box(es) < {min_px}px ignored (screenshot/mockup UI)")
        if flagged and sheet_out:
            tiles = []
            for p in sorted(flagged, key=lambda q: times[q])[:12]:
                img = cv2.imread(p)
                over = img.copy()
                for plat in platforms:
                    for (zx0, zy0, zx1, zy1) in ZONES[plat].values():
                        cv2.rectangle(over, (zx0, zy0), (zx1, zy1), (0, 0, 160), -1)
                img = cv2.addWeighted(over, 0.25, img, 0.75, 0)
                for (x0, y0, x1, y1) in flagged[p]:
                    cv2.rectangle(img, (int(x0), int(y0)), (int(x1), int(y1)), (0, 0, 255), 6)
                small = cv2.resize(img, (270, 480))
                tiles.append(F.labeled(small, bottom=labels[p] if stills else f"{times[p]:.1f}s", color=F.YELLOW))
            cv2.imwrite(str(sheet_out), F.grid(tiles, 6), [cv2.IMWRITE_JPEG_QUALITY, 85])
            warn("INFO", "layout", f"sheet of flagged frames → {sheet_out} (open it)")
        if not hits:
            warn("OK", "layout", f"no text in {'/'.join(platforms)} UI zones ({len(frames)} frames checked)")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("video", type=Path)
    p.add_argument("--platform", default="all", choices=["ig", "tiktok", "meta", "all"])
    p.add_argument("--every", type=float, default=0.5, help="layout sample interval (s)")
    p.add_argument("--strict", action="store_true", help="exit 1 when there is any WARN")
    p.add_argument("--json", type=Path, help="write the findings here")
    p.add_argument("--sheet", type=Path, help="default <video>.check.jpg")
    p.add_argument("--no-layout", action="store_true", help="skip the (slower) OCR text-zone check")
    p.add_argument("--min-text", type=int, default=28, help="ignore text boxes shorter than this (px at 1920 high)")
    a = p.parse_args()
    _heavy.heavy()  # one heavy job at a time on this machine
    if not a.video.exists():
        sys.exit(f"error: {a.video} not found")
    platforms = ["ig", "tiktok", "meta"] if a.platform == "all" else [a.platform]
    findings = []

    def warn(level, area, msg):
        findings.append({"level": level, "area": area, "msg": msg})
        print(f"  {level:<4} {area:<6} {msg}")

    print(f"check_export: {a.video}")
    img_ext = {".png", ".jpg", ".jpeg"}
    if a.video.is_dir() or a.video.suffix.lower() in img_ext:
        stills = sorted(f for f in ([a.video] if a.video.is_file() else a.video.iterdir()) if f.suffix.lower() in img_ext and not f.name.endswith(".check.jpg"))
        sheet = a.sheet or (a.video if a.video.is_dir() else a.video.parent) / "layout.check.jpg"
        check_layout(a.video, 0, platforms, 1.0, warn, sheet, a.min_text, stills=stills)
        n = sum(f["level"] == "WARN" for f in findings)
        print(f"{'⚠' if n else '✓'} {n} warning(s) — {len(stills)} still(s)")
        sys.exit(1 if (a.strict and n) else 0)
    info = ffprobe(a.video)
    dur = check_video(a.video, info, warn)
    check_audio(a.video, info, dur, warn)
    if not a.no_layout:
        check_layout(a.video, dur, platforms, a.every, warn, a.sheet or a.video.with_suffix(".check.jpg"), a.min_text)
    n = sum(f["level"] == "WARN" for f in findings)
    if a.json:
        a.json.write_text(json.dumps(findings, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{'⚠' if n else '✓'} {n} warning(s) — {a.video.name}")
    sys.exit(1 if (a.strict and n) else 0)


if __name__ == "__main__":
    main()
