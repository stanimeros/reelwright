#!/usr/bin/env python3
"""
study_reel.py — take a reel that worked apart, so its STRUCTURE can be reused (hook, rhythm, layout, texts — not its footage).

  tools/video/study_reel.py <link|file> --out <dir> [--lang el|en] [--no-speech]

A link is downloaded with yt-dlp into <dir> (public posts only, no login, once). Writes <dir>/study.json + sheet.jpg and prints:
  hook     the words and the on-screen text of the first 3 s, when the first word and the first cut come
  rhythm   shots, median / longest shot, changes per 10 s in each third. A change = the whole picture jumps between two frames
           1/12 s apart, or only part of it (a picture card, half of a split screen). A whip pan or a big gesture can count as
           one; a dissolve is missed, and a timelapse is only roughly right
  speech   words per second while speaking, share of the reel with speech, longest pause
  post     uploader, likes, comments, date when the site gives them: compare with the SAME account's other reels
  layout   per shot: where the biggest face is (full / top half / bottom half / none) and which bands hold text
  texts    every on-screen text with its time on screen and height in the frame (read by Apple Vision: Latin is reliable, Greek
           comes out as look-alike Latin letters — read those on the sheet)
The sheet has a frame per shot (one per ~4 s in long shots): OPEN IT, the numbers don't say why a shot works. Then pick a format of the video skill that fits
and copy lengths, order and text placement; never the clips, music or wording.
"""
import argparse
import json
import re
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _venv  # noqa: E402,F401
import _heavy  # noqa: E402
import cv2  # noqa: E402
import numpy as np  # noqa: E402

import _audio as A  # noqa: E402
import _frames as F  # noqa: E402
import _text as T  # noqa: E402
from _ocr import face_boxes, text_boxes  # noqa: E402

LOOK_EVERY = 4    # s of a shot per picture on the sheet
TEXT_EVERY = 0.5  # s between the frames read for text
BANDS = ((0.33, "top"), (0.66, "middle"), (1.01, "bottom"))


def fetch(link, out):
    """The reel as <out>/reel.mp4 (kept, so a re-run doesn't download again)."""
    if not re.match(r"https?://", link):
        f = Path(link)
        return f if f.exists() else sys.exit(f"error: {f} not found")
    f, src = out / "reel.mp4", out / "source.txt"
    if f.exists() and src.exists() and src.read_text().strip() == link:
        return f
    r = subprocess.run(["yt-dlp", "--no-playlist", "--force-overwrites", "-q", "-f", "bv*[height<=1920]+ba/b", "--merge-output-format", "mp4",
                        "-o", str(f), "--", link], capture_output=True, text=True)
    if r.returncode or not f.exists():
        sys.exit(f"error: yt-dlp could not get {link}\n{r.stderr.strip()[-400:]}\n(private or login-only post? save the video by hand and give the file)")
    src.write_text(link + "\n")
    return f


def stats(link):
    """{uploader, likes, comments, posted, caption} of a post, {} for a file or when the site doesn't say."""
    if not re.match(r"https?://", link):
        return {}
    r = subprocess.run(["yt-dlp", "--skip-download", "--no-playlist", "-q", "-J", "--", link], capture_output=True, text=True)
    d = json.loads(r.stdout) if r.returncode == 0 and r.stdout.strip() else {}
    return {k: d[f] for k, f in (("uploader", "uploader"), ("likes", "like_count"), ("comments", "comment_count"), ("views", "view_count"),
                                 ("posted", "upload_date"), ("caption", "description")) if d.get(f) is not None}


def face_place(boxes):
    """Biggest face of a frame → (place, width as a share of the frame)."""
    if not boxes:
        return "none", 0
    _x, y, w, h = max(boxes, key=lambda b: b[2])
    c = y + h / 2
    return ("bottom half" if c > 0.58 else "top half" if c < 0.25 else "full frame"), round(w, 2)


def read_texts(video, dur):
    """[{text, from, to, y}] on-screen texts, the same text in neighbouring samples joined."""
    from difflib import SequenceMatcher
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-i", str(video), "-vf", f"fps={1 / TEXT_EVERY},scale=720:-2", "-q:v", "3", f"{tmp}/%04d.jpg"], check=True)
        frames = sorted(Path(tmp).glob("*.jpg"))
        boxes = text_boxes(frames)
    out = []
    for i, p in enumerate(frames):
        t = i * TEXT_EVERY
        for text, conf, _x, y, _w, h in boxes[str(p)]:
            if conf < 0.3 or len(T.norm(text)) < 2:
                continue
            same = next((o for o in out if t - o["to"] < TEXT_EVERY * 1.5 and abs(o["y"] - (y + h / 2)) < 0.04
                         and SequenceMatcher(None, T.norm(o["text"]), T.norm(text)).ratio() > 0.6), None)
            if same:
                same["to"] = t
            else:
                out.append({"text": text, "from": t, "to": t, "y": round(y + h / 2, 3)})
    for o in out:
        o["to"] = round(min(dur, o["to"] + TEXT_EVERY), 2)
    return out


def picture_changes(video, fps=12, threshold=8.0, min_gap=0.3):
    """[t] where the picture jumps: all of it, or only one horizontal quarter of it (a picture card, half of a split
    screen). Subtitles alone are too small to move a quarter's mean this much; a peak must stand out from the usual motion."""
    ts, fr = F.low_res_stream(video, fps=fps)
    if len(fr) < 4:
        return []
    d = np.abs(np.diff(fr.astype(np.int16), axis=0)) / 2.55
    q = np.stack([x.mean(axis=(1, 2)) for x in np.array_split(d, 4, axis=1)], axis=1)  # frame × quarter
    # a cut is ONE jump: far above the frames just around it (a fast continuous zoom is high for many frames in a row)
    pad = np.pad(q, ((3, 3), (0, 0)), mode="edge")
    around = np.median(np.stack([pad[k: k + len(q)] for k in (0, 1, 2, 4, 5, 6)]), axis=0)
    jump = q >= np.maximum(3 * np.median(q, axis=0), 3 * around)
    hit = jump & (q >= threshold)
    out = []
    for i in np.where(hit.any(axis=1))[0]:
        t = round(float(ts[i + 1]), 2)
        if not out or t - out[-1] >= min_gap:
            out.append(t)
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("reel", help="link or video file")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--lang", help="spoken language (default: detected)")
    p.add_argument("--no-speech", action="store_true", help="skip the transcript (music-only reel)")
    a = p.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    video = fetch(a.reel, a.out)
    _heavy.heavy()  # one heavy job at a time on this machine
    meta = F.probe(video)
    dur = meta["dur"]
    if not dur or not meta["w"]:
        sys.exit(f"error: no video in {video}")

    cuts = [t for t in picture_changes(video) if 0.1 < t < dur - 0.3]  # not the end fade
    edges = [0.0, *cuts, dur]
    texts = read_texts(video, dur)
    shots, tiles, looks = [], [], []
    for s, e in zip(edges, edges[1:]):  # one look per shot, more in a long one (a slow zoom changes everything without a cut)
        n = max(1, min(6, round((e - s) / LOOK_EVERY)))
        looks.append([(t, img) for t in (min(s + (e - s) * (k + 0.5) / n, dur - 0.1) for k in range(n)) if (img := F.grab(video, t, 540)) is not None])
    with tempfile.TemporaryDirectory() as tmp:
        names = [[Path(tmp) / f"{i}_{k}.png" for k in range(len(ls))] for i, ls in enumerate(looks)]
        for ns, ls in zip(names, looks):
            for f, (_, img) in zip(ns, ls):
                cv2.imwrite(str(f), img)
        found = face_boxes([f for ns in names for f in ns])
    for (s, e), ls, ns in zip(zip(edges, edges[1:]), looks, names):
        if not ls:
            continue
        places = [face_place(found[str(f)]) for f in ns]
        face, size = max(places, key=lambda p: (sum(q[0] == p[0] for q in places), p[1]))
        bands = sorted({next(n for lim, n in BANDS if o["y"] < lim) for o in texts if o["from"] < e and o["to"] > s})
        shots.append({"from": round(s, 2), "to": round(e, 2), "face": face, "face_width": size, "text": bands})
        for t, img in ls:
            h = round(270 * img.shape[0] / img.shape[1])
            tiles.append(F.labeled(cv2.resize(img, (270, h)), f"{len(shots)}", f"{t:.1f} s  {face}"))

    words = []
    if meta["has_audio"] and not a.no_speech:
        import transcribe as TR
        lang = a.lang or "auto"
        words, _ = TR.listen(A.load_audio(video), lang)
        words = TR.drop_hallucinations(words)
    lens = [s["to"] - s["from"] for s in shots]
    third = dur / 3
    study = {"source": a.reel, "post": stats(a.reel), "duration": round(dur, 1), "size": [meta["w"], meta["h"]], "fps": meta["fps"],
             "shots": shots, "median_shot": round(statistics.median(lens), 2), "longest_shot": round(max(lens), 2),
             "changes_per_10s": [round(sum(k * third <= c < (k + 1) * third for c in cuts) / third * 10, 1) for k in range(3)],
             "hook": {"first_change": cuts[0] if cuts else None, "first_word": words[0]["start"] if words else None,
                      "words": " ".join(w["word"] for w in words if w["start"] < 3), "texts": [o["text"] for o in texts if o["from"] < 3]},
             "texts": texts}
    if words:
        gaps = [b["start"] - x["end"] for x, b in zip(words, words[1:])]
        talk = sum(w["end"] - w["start"] for w in words) + sum(g for g in gaps if 0 < g < 0.3)
        study["speech"] = {"language": lang, "words_per_s": round(len(words) / max(talk, 0.1), 1), "share": round(min(1, talk / dur), 2),
                           "longest_pause": round(max([0, *gaps]), 2), "text": " ".join(w["word"] for w in words)}
    (a.out / "study.json").write_text(json.dumps(study, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    cv2.imwrite(str(a.out / "sheet.jpg"), F.grid(tiles, 8), [cv2.IMWRITE_JPEG_QUALITY, 85])

    h, sp = study["hook"], study.get("speech")
    post = study["post"]
    if post:
        print("post    " + " · ".join(f"{k} {post[k]}" for k in ("uploader", "likes", "comments", "views", "posted") if k in post))
    print(f"{dur:.1f} s, {meta['w']}x{meta['h']}, {meta['fps']:g} fps")
    print(f"hook    first change {h['first_change']} s, first word {h['first_word']} s · says «{h['words']}» · shows {h['texts'][:6]}")
    print(f"rhythm  {len(shots)} shots, median {study['median_shot']} s, longest {study['longest_shot']} s, changes/10 s by third {study['changes_per_10s']}")
    print(f"speech  {sp['words_per_s']} words/s, {sp['share']:.0%} of the reel, longest pause {sp['longest_pause']} s ({sp['language']})" if sp else "speech  none")
    for name in ("full frame", "top half", "bottom half", "none"):
        n = sum(s["to"] - s["from"] for s in shots if s["face"] == name)
        if n:
            print(f"layout  face {name}: {n / dur:.0%} of the time")
    held = [o for o in texts if o["to"] - o["from"] >= 1.5][:15]  # titles and cards; the captions are in study.json
    for o in held:
        print(f"text    {o['from']:.1f}-{o['to']:.1f} s at {o['y']:.0%} height: {o['text']}")
    print(f"text    {len(texts) - len(held)} shorter ones (captions) in study.json")
    print(f"✓ {a.out / 'study.json'}, {a.out / 'sheet.jpg'}  (open the sheet)")


if __name__ == "__main__":
    main()
