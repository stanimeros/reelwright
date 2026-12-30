#!/usr/bin/env python3
"""
find_flaws.py — what is left to LOOK at in a reel's talking takes, as a list and a sheet.

  tools/video/find_flaws.py --takes <src/.../takes.js> --transcripts <clip>/transcripts.json [--sheet <dir>]
  → <clip>/flaws.json  [{code, src, start, end, kind, fix, why, cut?, inside?}]

fix "cut"    — proven by the sound. make_takes.py already cuts these in free-talk takes; here they show up only for
               takes timed another way (whole takes of a script), `make_takes.py --flaws` applies them:
  noise       a stretch (0.15–1.5 s) that is mostly noise, not voice: median spectral flatness of its loud frames
              ≥ 0.30 (speech ≤ 0.27) — throat-clear, cough, breath, bump. Cut whole, with up to 0.1 s of air kept on
              each side (never into a neighbour).
  held        one sound held steady ≥ 0.3 s — «ααα», a drawn-out word end («καιιι», «τααα»): the spectrum barely
              changes over 100 ms (speech changes every ~0.1 s; _audio.held_runs). On its own → cut whole; at the
              take's start → `from` moves past it; at a word's end → trimmed to a natural 0.15 s vowel (written to
              `trims`, the kit fades 2 frames at the cut).
  hesitation  an «εμ» the transcript wrote out: cut with the quiet around it, or from dip to dip when it touches a word
fix "review" — needs your judgement, never applied automatically:
  restart     the same ≥ 2 words said again within 8 s (the user's rule: the last complete take wins)
  opener      a take that starts with «λοιπόν / οπότε / ουσιαστικά / δηλαδή»
  no-face / blur / jolt   picture: face out of frame ≥ 0.6 s, focus hunt, a bump
  eyes-off    a glance at the script WITHOUT a head tilt: the eye area differs from the take's usual (lens) look —
          kit-free, per take (eyes_off). Usually in the air at an edge → trim; mid-speech → another pass.
  look-down   eyes off the lens ≥ 0.25 s — reading the script on the laptop: the face box sits ≥ 3 % of the
          frame height lower than the usual eye-line (25th percentile over all the reel's takes: one camera setup) AND
          ≥ 3 % smaller than usual (the head tilts away; leaning in lowers the box too but makes it bigger). `cut`
          holds the suggested cut (to the take's edge when the look touches it): a look at an edge is usually
          in the air before/after the line → apply it; one in the middle of speech → pick another passage.
To apply a review item, set "fix": "cut" + "cut": [a, b] and "manual": true — manual entries survive a re-run.
"""
import argparse
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _venv  # noqa: E402,F401
import _heavy  # noqa: E402
import cv2  # noqa: E402
import numpy as np  # noqa: E402

import _audio as A  # noqa: E402
import _frames as F  # noqa: E402
import _takes as TK  # noqa: E402
import _text as T  # noqa: E402
from cut_sheet import envelope_strip  # noqa: E402

NOISE_FLAT = 0.30   # median flatness of a noise stretch's loud frames (speech ≤ 0.27, throat-clear 0.33)
HOLD_KEEP = 0.15    # s of a drawn-out vowel a trimmed word keeps (a normal stressed vowel is 0.1–0.2 s)
AIR = TK.KEEP / 2     # s of quiet kept next to a voice when a sound beside it is cut


def load_takes(takes_js):
    out = TK.load(takes_js)
    for t in out:
        if t["media"] is None or t["media"].suffix.lower() not in TK.VIDEO:
            sys.exit(f"error: no media for {t['src']} ({takes_js})")
        t["cuts"] = t["gaps"]
    return out


def words_for(transcripts, media):
    return (TK.clip_entry(transcripts, Path(media).stem) or {}).get("words", [])


def regions(db, lv):
    """Voice regions (soft edges included), overlapping ones merged."""
    out = []
    for s, e in sorted(A.voice_regions(db, lv)):
        if out and s <= out[-1][1]:
            out[-1][1] = max(out[-1][1], e)
        else:
            out.append([s, e])
    return out


def sound_flaws(take, audio, db, lv, flat, words):
    """noise + held + hesitation: the automatic cuts (see the module doc)."""
    frm, to = take["from"], take["to"]
    regs = regions(db, lv)
    out = []

    def whole(k):
        """Cut range for voice region k: the sound and the quiet around it, up to AIR from the voices beside it."""
        rs, re_ = regs[k]
        a = frm if rs <= frm + 0.05 or not k else regs[k - 1][1] + AIR
        b = to if re_ >= to - 0.05 or k + 1 == len(regs) else regs[k + 1][0] - AIR
        a, b = min(a, rs), max(b, re_)  # a neighbour closer than AIR: the sound's own edges
        return max(a, frm), min(b, to)

    noise = []
    for k, (rs, re_) in enumerate(regs):
        if re_ <= frm or rs >= to or not 0.15 <= re_ - rs <= 1.5:
            continue
        loud = [i for i in range(int(rs / 0.05), min(len(flat), int(re_ / 0.05)))
                if db[int(i * 0.05 / A.HOP): int((i + 1) * 0.05 / A.HOP)].max() >= lv.voice]
        if loud and float(np.median(flat[loud])) >= NOISE_FLAT:
            noise.append((rs, re_))
            out.append({"kind": "noise", "fix": "cut", "start": round(rs, 2), "end": round(re_, 2), "cut": [round(x, 2) for x in whole(k)],
                        "why": f"noise {re_ - rs:.1f} s (throat / cough / breath, flatness {float(np.median(flat[loud])):.2f})"})
    # longer than 1 s = a hum in the room (a drone, a fan), not a voice
    runs = [r for r in A.held_runs(audio, db, lv, frm, to) if r[1] - r[0] <= 1.0 and not any(n0 < r[1] and n1 > r[0] for n0, n1 in noise)]
    whole_done = set()
    for hs, he in runs:
        k = next((i for i, r in enumerate(regs) if r[0] - 0.05 <= hs and he <= r[1] + 0.05), None)
        # an «εεε» on its own: its voice stretch is mostly held — all held runs in it added up (a flicker
        # splits one «εεε» in two, 20261215 S1)
        held_in = sum(min(e_, regs[k][1]) - max(s_, regs[k][0]) for s_, e_ in runs
                      if k is not None and s_ < regs[k][1] and e_ > regs[k][0]) if k is not None else 0
        if k in whole_done or sum(min(w["e"], he) - max(w["s"], hs) > 0.05 for w in words) > 1:  # two words in it: fast talk, not a held sound
            continue
        f = {"kind": "held", "fix": "cut", "start": hs, "end": he, "why": f"held sound {he - hs:.1f} s («εεε» / drawn vowel)"}
        if k is not None and held_in >= 0.7 * (regs[k][1] - regs[k][0]):
            whole_done.add(k)
            f["start"], f["end"] = round(regs[k][0], 2), round(regs[k][1], 2)
            f["cut"] = [round(x, 2) for x in whole(k)]
        elif hs <= frm + 0.3:                                                     # glued to the first word
            f["cut"], f["start_in_word"] = [frm, A.word_dip(db, he, window=0.12) or he], True
        else:                                                                     # a word's drawn-out end
            f["cut"], f["inside"] = [round(hs + HOLD_KEEP, 2), he], True
        out.append(f)
    for w in words:
        if not T.is_filler(w["w"]) or w["s"] < frm or w["e"] > to or any(f["cut"][0] < w["e"] and f["cut"][1] > w["s"] for f in out):
            continue
        k = max(range(len(regs)), key=lambda i: min(regs[i][1], w["e"]) - max(regs[i][0], w["s"]), default=None)
        if k is not None and regs[k][1] - regs[k][0] <= w["e"] - w["s"] + 0.35:   # on its own, quiet around it
            c = whole(k)
        else:                                                                     # it touches a word: dip to dip
            c = (A.word_dip(db, w["s"]) or w["s"], A.word_dip(db, w["e"]) or w["e"])
        if c[1] - c[0] >= 0.05:
            out.append({"kind": "hesitation", "fix": "cut", "start": w["s"], "end": w["e"], "cut": [round(x, 2) for x in c], "why": f"«{w['w']}»"})
    # never a cut that takes a word out (a trimmed vowel keeps its word)
    mids = [(w["s"] + w["e"]) / 2 for w in words if not T.is_filler(w["w"])]
    return [f for f in out if f.get("inside") or not any(f["cut"][0] < m < f["cut"][1] for m in mids)]


def word_notes(take, words):
    """review notes from the words (never applied automatically)."""
    frm, to = take["from"], take["to"]
    ws = [w for w in words if w["e"] > frm + 0.05 and w["s"] < to]
    out = []

    def note(kind, why, s, e):
        out.append({"kind": kind, "fix": "review", "why": why, "start": round(s, 2), "end": round(e, 2)})
    toks = [(k, T.norm(w["w"])) for k, w in enumerate(ws) if not T.is_filler(w["w"])]
    done = -1
    for a in range(len(toks)):
        for b in range(a + 2, min(len(toks), a + 7)):
            if toks[a][0] <= done or ws[toks[b][0]]["s"] - ws[toks[a][0]]["s"] > 8:
                break
            if toks[a][1] == toks[b][1] and a + 1 < b and b + 1 < len(toks) and toks[a + 1][1] == toks[b + 1][1]:
                i0, j0 = toks[a][0], toks[b][0]
                note("restart", f"«{' '.join(w['w'] for w in ws[i0:j0])}» said again", ws[i0]["s"], ws[j0]["s"])
                done = j0
                break
    first = next((w for w in ws if not T.is_filler(w["w"]) and w["s"] >= frm - 0.05), None)
    if first and T.norm(first["w"]) in T.SOFT_FILLERS:
        note("opener", f"take opens with «{first['w']}»", first["s"], first["e"])
    return out


# ── picture ─────────────────────────────────────────────────────────────────────────────────
_face = None


def visual_flaws(take, fps=5, width=270):
    global _face
    if _face is None:
        _face = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
    meta = F.probe(take["media"])
    h = max(2, int(round(width * (meta["h"] or 16) / (meta["w"] or 9) / 2)) * 2)
    dur = take["to"] - take["from"]
    r = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{take['from']:.3f}", "-t", f"{dur:.3f}",
                        "-i", str(take["media"]), "-an", "-vf", f"fps={fps},scale={width}:{h},format=gray",
                        "-f", "rawvideo", "-"], capture_output=True)
    buf = np.frombuffer(r.stdout, np.uint8)
    n = len(buf) // (width * h)
    if n < 3:
        return []
    fr = buf[: n * width * h].reshape(n, h, width)
    ts = take["from"] + np.arange(n) / fps
    boxes = [_face.detectMultiScale(f, 1.15, 5, minSize=(width // 7, width // 7)) for f in fr]
    faces = np.array([len(b) > 0 for b in boxes])
    # face top (share of the frame height) for the look-down check, decided across the whole recording in main()
    big = [max(b, key=lambda r: r[2]) if len(b) else None for b in boxes]
    take["_eyes"] = (ts, np.array([r[1] / h if r is not None else np.nan for r in big]),
                     np.array([r[3] / h if r is not None else np.nan for r in big]), fps)
    sharp = np.array([cv2.Laplacian(f, cv2.CV_64F).var() for f in fr])
    diff = np.r_[0, np.abs(np.diff(fr.astype(np.int16), axis=0)).mean(axis=(1, 2)) / 2.55]
    out = []

    def runs(mask, min_len):
        k = 0
        while k < n:
            if mask[k]:
                j = k
                while j < n and mask[j]:
                    j += 1
                if (j - k) / fps >= min_len:
                    yield float(ts[k]), float(ts[j - 1]) + 1 / fps
                k = j
            else:
                k += 1

    if faces.mean() >= 0.5:
        for s, e in runs(~faces, 0.6):
            out.append({"kind": "no-face", "fix": "review", "why": f"face out of frame {e - s:.1f} s", "start": round(s, 2), "end": round(e, 2)})
    med = float(np.median(sharp))
    for s, e in runs(sharp < 0.35 * med, 0.4):
        out.append({"kind": "blur", "fix": "review", "why": f"soft picture {e - s:.1f} s", "start": round(s, 2), "end": round(e, 2)})
    base = float(np.median(diff[1:]))
    for k in range(1, n):
        if diff[k] >= max(12.0, 3 * base):
            out.append({"kind": "jolt", "fix": "review", "why": f"picture jumps ({diff[k]:.0f} vs ~{base:.0f})",
                        "start": round(float(ts[k]) - 1 / fps, 2), "end": round(float(ts[k]), 2)})
    return out



# ── sheet ───────────────────────────────────────────────────────────────────────────────────
def eyes_off(take, fps=10, width=540, min_len=0.2):
    """Eyes off the lens WITHOUT a head tilt (a glance down at the script): the eye area (face box 22–50 % high,
    64×24, contrast-normalized) compared with the take's median eye area (= looking at the lens most of the
    time). Speech jitter stays ≤ ~0.35; a glance is 0.45–0.6. Threshold per take: max(0.40, median + 3 σ of
    the calm 80 %). Blinks are shorter than min_len."""
    meta = F.probe(take["media"])
    h = max(2, int(round(width * (meta["h"] or 16) / (meta["w"] or 9) / 2)) * 2)
    r = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{take['from']:.3f}", "-t", f"{take['to'] - take['from']:.3f}",
                        "-i", str(take["media"]), "-an", "-vf", f"fps={fps},scale={width}:{h},format=gray", "-f", "rawvideo", "-"],
                       capture_output=True)
    buf = np.frombuffer(r.stdout, np.uint8)
    n = len(buf) // (width * h)
    if n < 5:
        return []
    fr = buf[: n * width * h].reshape(n, h, width)
    ts = take["from"] + np.arange(n) / fps
    bands = []
    for f in fr:
        b = _face.detectMultiScale(f, 1.15, 5, minSize=(width // 6, width // 6))
        if not len(b):
            bands.append(None)
            continue
        x, y, w, hh = max(b, key=lambda q: q[2])
        band = cv2.resize(f[y + int(0.22 * hh): y + int(0.5 * hh), x + int(0.1 * w): x + int(0.9 * w)], (64, 24)).astype(np.float32)
        bands.append((band - band.mean()) / (band.std() + 1e-6))
    played = [i for i in range(n) if bands[i] is not None and not any(a <= ts[i] < b for a, b in take["cuts"])]
    if len(played) < 5:
        return []
    ref = np.median(np.stack([bands[i] for i in played]), axis=0)
    d = np.full(n, np.nan)
    for i in played:
        d[i] = float(np.abs(bands[i] - ref).mean())
    vals = d[played]
    calm = vals[vals < np.percentile(vals, 80)]
    thr = max(0.40, float(np.median(vals) + 3 * np.std(calm)))
    off = np.nan_to_num(d, nan=0) >= thr
    out, k = [], 0
    while k < n:
        if not off[k]:
            k += 1
            continue
        j = k
        while j < n and off[j]:
            j += 1
        s, e = float(ts[k]), float(ts[j - 1]) + 1 / fps
        if e - s >= min_len:
            cs = take["from"] if s - take["from"] < 0.3 else s
            ce = take["to"] if take["to"] - e < 0.3 else e
            edge = "start" if cs == take["from"] else "end" if ce == take["to"] else "middle"
            out.append({"kind": "eyes-off", "fix": "review", "why": f"eyes off the lens {e - s:.1f} s ({edge}, {np.nanmax(d[k:j]):.2f} vs ≤ {thr:.2f})",
                        "start": round(s, 2), "end": round(e, 2), "cut": [round(cs, 2), round(ce, 2)]})
        k = j
    return out


LOOK_DOWN = 0.03    # face top this much (share of frame height) below the usual eye-line = looking at the laptop…
LOOK_SHRINK = 0.97  # …and the face box ≤ 97 % of its usual height (tilted away; measured: 0.167 → 0.150)


def look_down(take, same_media, min_len=0.25):
    if "_eyes" not in take:
        return []
    ys = np.concatenate([u["_eyes"][1] for u in same_media if "_eyes" in u])
    hs = np.concatenate([u["_eyes"][2] for u in same_media if "_eyes" in u])
    ys, hs = ys[~np.isnan(ys)], hs[~np.isnan(hs)]
    if len(ys) < 5:
        return []
    base, base_h = float(np.percentile(ys, 25)), float(np.median(hs))
    ts, y, hh, fps = take["_eyes"]
    # lower AND smaller: the head tilts away from the lens (leaning in also lowers the box, but makes it bigger)
    down = (np.nan_to_num(y, nan=0) > base + LOOK_DOWN) & (np.nan_to_num(hh, nan=9) < base_h * LOOK_SHRINK)
    out, k, n = [], 0, len(ts)
    while k < n:
        if not down[k]:
            k += 1
            continue
        j = k
        while j < n and down[j]:
            j += 1
        s, e = float(ts[k]), float(ts[j - 1]) + 1 / fps
        if e - s >= min_len:
            cs = take["from"] if s - take["from"] < 0.3 else s
            ce = take["to"] if take["to"] - e < 0.3 else e
            edge = "start" if cs == take["from"] else "end" if ce == take["to"] else "middle"
            out.append({"kind": "look-down", "fix": "review", "why": f"eyes off the lens {e - s:.1f} s ({edge}, +{(np.nanmax(y[k:j]) - base) * 100:.1f} %)",
                        "start": round(s, 2), "end": round(e, 2), "cut": [round(cs, 2), round(ce, 2)]})
        k = j
    return out


def sheet(flaws, db_of, words_of, out_dir, per_page=6, width=270):
    out_dir.mkdir(parents=True, exist_ok=True)
    pages = []
    for p in range(0, len(flaws), per_page):
        rows = []
        for f in flaws[p: p + per_page]:
            media = f["_media"]
            s, e = f["start"], f["end"]
            tiles = [F.labeled(F.grab(media, t, width) if F.grab(media, t, width) is not None else F.blank(width, 480),
                               bottom=lbl) for t, lbl in ((s - 0.25, f"before {s - 0.25:.2f}"), ((s + e) / 2, f"mid {(s + e) / 2:.2f}"),
                                                          (e + 0.25, f"after {e + 0.25:.2f}"))]
            row = F.hstack(tiles)
            db, lv = db_of(media)
            ws = [(w["w"], w["s"], w["e"]) for w in words_of(media)]
            lo, hi = f.get("cut", (s, e))
            strip = envelope_strip(db, lv, ws, lo, hi, row.shape[1])
            head = F.labeled(F.blank(row.shape[1], 2),
                             top=f"{f['code']}  {f['kind']} · {f['fix'].upper()}  {f['why']}"
                             + (f"  cut {f['cut'][0]:.2f}-{f['cut'][1]:.2f}" if f.get("cut") else ""),
                             color=F.YELLOW if f["fix"] == "cut" else F.WHITE)
            rows.append(F.vstack([head, row, strip], pad=0))
        img = F.vstack(rows)
        path = out_dir / f"flaws_p{p // per_page + 1}.jpg"
        cv2.imwrite(str(path), img, [cv2.IMWRITE_JPEG_QUALITY, 80])
        pages.append(path)
    return pages


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--takes", type=Path, required=True, help="takes.js from make_takes.py")
    ap.add_argument("--transcripts", type=Path, required=True)
    ap.add_argument("--out", type=Path, help="flaws.json (default: next to the transcripts)")
    ap.add_argument("--sheet", type=Path, help="folder for flaws_p*.jpg")
    a = ap.parse_args()
    _heavy.heavy()  # one heavy job at a time on this machine
    transcripts = json.loads(a.transcripts.read_text(encoding="utf-8"))
    takes = load_takes(a.takes)
    cache = {}

    def env(media):
        if media not in cache:
            au = A.load_audio(media)
            db = A.envelope_db(au)
            cache[media] = (au, db, A.Levels(db), A.flatness(au))
        return cache[media]

    flaws = []
    for t in takes:
        au, db, lv, flat = env(t["media"])
        words = words_for(transcripts, t["media"])
        found = sound_flaws(t, au, db, lv, flat, words) + word_notes(t, words)
        found += visual_flaws(t)
        found += eyes_off(t)
        t["_found"] = found
    for t in takes:
        found = t.pop("_found") + look_down(t, takes)
        for f in found:
            if not any(c0 <= f["start"] and f["end"] <= c1 for c0, c1 in t["cuts"]):  # already removed
                flaws.append({"code": t["code"], "src": t["src"], **f, "_media": t["media"]})
    order = [t["code"] for t in takes]
    flaws.sort(key=lambda f: (order.index(f["code"]), f["start"]))
    for f in flaws:
        cut = f"  cut {f['cut'][0]:.2f}–{f['cut'][1]:.2f}" if f.get("cut") else ""
        print(f"  {'✂' if f['fix'] == 'cut' else '?'} {f['code']:<6} {f['start']:7.2f}–{f['end']:<7.2f} {f['kind']:<10} {f['why']}{cut}")
    out = a.out or a.transcripts.with_name("flaws.json")
    manual = [f for f in json.loads(out.read_text(encoding="utf-8")) if f.get("manual")] if out.exists() else []
    out.write_text(json.dumps(manual + [{k: v for k, v in f.items() if k != "_media"} for f in flaws], ensure_ascii=False, indent=1) + "\n",
                   encoding="utf-8")
    if a.sheet and flaws:
        words_of = lambda m: words_for(transcripts, m)  # noqa: E731
        for p in sheet(flaws, lambda m: env(m)[1:3], words_of, a.sheet):
            print(f"  sheet {p}")
    n = sum(f["fix"] == "cut" for f in flaws)
    print(f"✓ {n} to cut, {len(flaws) - n} to review" + (f", {len(manual)} manual kept" if manual else "") + f" → {out}")


if __name__ == "__main__":
    main()
