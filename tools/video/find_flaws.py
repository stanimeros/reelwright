#!/usr/bin/env python3
"""
find_flaws.py — find the bad moments inside the talking takes of a reel (or one long clip): hesitations,
restarts, untranscribed sounds, drawn-out words, words whisper wasn't sure of, and picture problems (face out
of frame, blur, a jolt). Writes them as a list make_takes.py can cut (--flaws) and a sheet to look at.

  tools/video/find_flaws.py --takes <src/.../takes.js> --transcripts <transcripts.json> \
      [--out <clip>/flaws.json] [--sheet <dir>] [--codes H1,D1] [--pad 0.2] [--no-visual]
  tools/video/find_flaws.py <media> --transcripts <transcripts.json> [--from 10 --to 40] [...]

Inputs: takes.js from make_takes.py (each take's src/from/to/cuts; media folder from its MEDIA) or one media
file; the deep transcripts.json from transcribe.py. Best with a transcript made with the filler prompt
(transcribe.py default since 2026-12-15): whisper then WRITES «εεε / ε / μμ» as words. Older transcripts
still get the restart / hidden-sound / drawn-out / visual checks — re-run transcribe.py --force on the kept
takes to get the hesitations too.

Output: flaws.json = [{code, src, start, end, kind, fix, why, cut?}], printed as a table (entries you add or
change by hand with "manual": true are kept when it is re-run):
  fix "cut"     safe to remove (a separate sound with dips around it) — make_takes.py --flaws adds `cut` [a, b] to the take's cuts (or moves
                from/to when it sits at the take's start/end) and drops its words from the subtitles
  fix "review"  look/listen first (the sheet row shows frames + the voice envelope); cut by hand if bad
Kinds (how it decides):
  hesitation  a filler word (_text.is_filler: εεε, ε, εμ, μμ…) → cut from the previous word's decay + pad to
              the next word's onset − pad (pad = --pad, 0.2 s: the user's "breath" rule), so no syllable of the
              neighbours is touched (_audio onset/decay, as check_cuts.py measures them). Only when the flagged
              sound has really ended before the next word starts — glued together → review
  restart     the same ≥2 words (or one long word, ≥5 letters, repeated back to back) said again within 8 s
              with ≤4 words between → review with a suggested `cut` (first attempt out, last kept — the user's
              rule: the last complete take wins). Not automatic: a restart is usually one breath with no dip
              between words and whisper's times are ±1 word there (20261215 P1). Edges in clear dips on the
              sheet → set "fix": "cut" in flaws.json
  soft-filler λοιπόν / οπότε / ουσιαστικά / δηλαδή opening a take, or drawn out inside it → review (real words,
              usually glued to the next one: «Ουσιαστικά το», «Οπότε το» — cut by hand where the sheet shows a
              dip: "fix": "cut" + "cut": [a, b] in flaws.json)
Fully automatic is only what the sound itself separates (hesitations, stray sounds): whisper's word times
drift 0.3–1 s around hesitations and restarts, and real word edges inside one breath need forced alignment
(not installed: torch/torchaudio ≈1 GB).
  noise       a stretch of sound (0.15–1.5 s) that is mostly NOISE, not voice: median spectral flatness of its
              loud frames ≥ 0.30 (speech ≤ 0.27; _audio.flatness) — throat-clear, cough, breath, bump. Whisper
              hides these («Εμ», a stretched next word), so this ignores the words. Dips on both sides → cut
              (at the take's start: `from` moves past it); touching speech → review
  held        one sound held steady ≥0.3 s (spectrum barely changes — _audio.held_runs; speech changes every
              ~0.1 s): «εεε», «ααα», «εμμ» or a drawn-out word end. On its own → cut; at the take's start →
              from moves; at a word's end → trimmed to a 0.15 s vowel (kit fades 2 frames at cut edges)
  hidden      voice-level sound ≥0.2 s with no word on it (a hesitation whisper dropped, a cough, a laugh):
              ≤0.8 s and quiet around it → cut, longer → review (could be real words whisper missed)
  drawn       a word with ≥0.7 s and ≥2.2× its normal length of VOICED sound (a stretched vowel, «όταααν»;
              whisper's span alone lies — it swallows pauses) → review: can't be cut cleanly, choose another take / cover with b-roll
  unsure      whisper confidence p < 0.4 (needs a transcript with "p") → review: mumbled / mispronounced
  no-face     a take that shows a face (≥50% of samples) loses it for ≥0.6 s (turned away, walked out) → review
  blur        sharpness (Laplacian variance) < 35% of the take's median for ≥0.4 s (focus hunt) → review
  jolt        frame-to-frame change > 3× the take's median and ≥12 (bump, grab, someone in front) → review
Flaws inside a take's existing pause cuts are skipped. Visual checks sample 5 fps at 270 px (fast).
"""
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _venv  # noqa: E402,F401
import cv2  # noqa: E402
import numpy as np  # noqa: E402

import _audio as A  # noqa: E402
import _frames as F  # noqa: E402
import _text as T  # noqa: E402
from cut_sheet import envelope_strip  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
ENTRY_RE = re.compile(r'^\s*"?(?P<code>[\w-]+)"?:\s*\{\s*src:\s*"(?P<src>[^"]+)",\s*from:\s*(?P<from>[\d.]+),\s*to:\s*(?P<to>[\d.]+)(?P<rest>[^}]*)\}', re.M)
CUTS_RE = re.compile(r"\[\s*([\d.]+)\s*,\s*([\d.]+)\s*\]")
PREFIX_RE = re.compile(r"^[A-Za-z]+\d*[a-z]?_(?=IMG_|VID_|PXL_)")
NOISE_FLAT = 0.30
HOLD_KEEP = 0.15  # s of a drawn-out vowel a trimmed word keeps (a normal stressed vowel is 0.1–0.2 s)
EXPECT = lambda w: 0.12 + 0.075 * len(T.norm(w))  # noqa: E731  normal spoken length of a word (s)


def voiced(db, lv, s, e):
    """Seconds of voice-level sound in [s, e] — whisper's word span often includes the pause around it."""
    seg = db[int(s / A.HOP): int(e / A.HOP)]
    return float((seg >= lv.voice).sum()) * A.HOP


# ── inputs ──────────────────────────────────────────────────────────────────────────────────
def find_media(media_dir, src):
    for ext in (".mov", ".MOV", ".mp4", ".m4a"):
        p = media_dir / f"{src}{ext}"
        if p.exists():
            return p
    sys.exit(f"error: no media for {src} in {media_dir}")


def words_for(transcripts, path):
    """Words [{w, s, e, p?}] of the transcript entry for this media (keys: original take names)."""
    stem = PREFIX_RE.sub("", Path(path).stem).lower()
    for k, e in transcripts.items():
        if PREFIX_RE.sub("", Path(k).stem).lower() == stem:
            return e.get("words", []), e
    sys.exit(f"error: {Path(path).name} is not in the transcripts")


def load_takes(takes_js):
    text = Path(takes_js).read_text(encoding="utf-8")
    m = re.search(r'const MEDIA\s*=\s*"([^"]+)"', text)
    if not m:
        sys.exit(f"error: no MEDIA in {takes_js}")
    media_dir = ROOT / "public" / m.group(1)
    out = []
    for e in ENTRY_RE.finditer(text):
        cm = re.search(r"cuts:\s*\[((?:\s*\[[^\]]*\]\s*,?)*)\s*\]", e.group("rest"))
        cuts = [(float(x), float(y)) for x, y in CUTS_RE.findall(cm.group(1))] if cm else []
        out.append({"code": e.group("code"), "src": e.group("src"), "from": float(e.group("from")),
                    "to": float(e.group("to")), "cuts": cuts, "media": find_media(media_dir, e.group("src"))})
    return out


# ── audio checks ────────────────────────────────────────────────────────────────────────────
def decay_after(db, lv, t):
    return A.speech_end_after(db, t, lv)


def onset_at(db, lv, s, e):
    o = A.speech_onset(db, lv, t_from=max(0.0, s - 0.2), t_to=e + 0.05)
    return o if o is not None else s


def onset_before(db, lv, t, back=0.6, fwd=0.3):
    """(dip_start, onset) of the word whisper places at ~t, found from the sound: if t is inside voice, the
    onset of that voiced stretch (walk back to its dip); if t is in a dip, the next onset (within fwd). A
    restart's second attempt begins there; riding forward from the previous word's decay overshoots when
    whisper's times drift (P1 20261215 lost «πάνω»). None if there is no dip in the window."""
    k = min(len(db) - 1, int(t / A.HOP))
    lo = max(0, int((t - back) / A.HOP))
    if db[k] < lv.voice:                     # in a dip: the onset is ahead
        hi = min(len(db) - 1, int((t + fwd) / A.HOP))
        j = k
        while j < hi and db[j] < lv.voice:
            j += 1
        if j >= hi:
            return None
        on = j
    else:                                    # in voice: back to where this stretch started
        while k > lo and db[k] >= lv.voice:
            k -= 1
        if k <= lo:
            return None
        on = k + 1
    k = on - 1
    while k > lo and db[k] < lv.voice:       # the dip before the onset
        k -= 1
    return (k + 1) * A.HOP, on * A.HOP


def audio_flaws(take, words, db, lv, pad, flat=None, audio=None):
    frm, to = take["from"], take["to"]
    ws = [w for w in words if w["e"] > frm + 0.05 and w["s"] < to]  # words overlapping the take
    out = []

    def add(kind, fix, why, s, e, cut=None, **extra):
        out.append({"kind": kind, "fix": fix, "why": why, "start": round(s, 2), "end": round(e, 2),
                    **({"cut": [round(cut[0], 2), round(cut[1], 2)]} if cut else {}), **extra})

    def cut_between(i, j):
        """Cut words ws[i..j-1] by their SOUND, not whisper's times (they drift ±0.5 s): from where the previous
        word has decayed (+pad) to where the next voice after the flagged sound starts (−pad); at the take's
        start/end the range runs to from/to. None when the flagged sound is glued to a neighbour (no dip)."""
        flag_end = decay_after(db, lv, ws[j - 1]["e"])          # rides through the stretched «εεε» to its end
        if j < len(ws):
            # the next word's onset: the dip-based search around whisper's start for it first (riding forward
            # from flag_end overshoots when the «εεε» runs quietly into it — 20261215 S1 lost «είναι»)
            ob = onset_before(db, lv, ws[j]["s"])
            lo = decay_after(db, lv, ws[i - 1]["e"]) if i > 0 else frm
            if ob and ob[1] > lo + 0.1:
                nxt = ob[1]
                flag_end = min(flag_end, ob[0])
            else:
                nxt = A.speech_onset(db, lv, t_from=flag_end, t_to=max(ws[j]["e"], flag_end) + 1.0)
            if nxt is None:
                return None
        prev_end = decay_after(db, lv, ws[i - 1]["e"]) if i > 0 else frm
        flag_on = A.speech_onset(db, lv, t_from=prev_end, t_to=flag_end + 0.05)
        if flag_on is None or flag_on >= flag_end - 0.1:  # no dip between the previous word and the flagged one
            return None
        # glued to the NEXT word: the flagged sound can't be much longer than the flagged words themselves
        # («Οπότε το δουλεύω» — the decay of «Οπότε» rides through «το» and the cut would eat it). Whisper's
        # span of the flagged words + 0.4 s covers its drift around hesitations (measured up to ~0.4 s).
        span = max(ws[j - 1]["e"] - ws[i]["s"], sum(EXPECT(w["w"]) for w in ws[i:j]))
        if flag_end - flag_on > span + 0.4:
            return None
        # the air never reaches into the flagged sound itself
        a = frm if i == 0 else min(prev_end + pad, flag_on - 0.03)
        b = to if j >= len(ws) else max(nxt - pad, flag_end + 0.03)
        if i > 0 and j < len(ws) and b - a < 0.15:  # short gaps: split the air evenly instead
            room = max(0.0, (nxt - prev_end) - (flag_end - flag_on) - 0.1) / 2
            a, b = prev_end + min(pad, room), nxt - min(pad, room)
        return (a, b) if b - a >= 0.12 else None

    # hesitations (written out by the filler prompt)
    i = 0
    while i < len(ws):
        if T.is_filler(ws[i]["w"]):
            j = i
            while j < len(ws) and T.is_filler(ws[j]["w"]):
                j += 1
            c = cut_between(i, j)
            txt = " ".join(w["w"] for w in ws[i:j])
            if c:
                add("hesitation", "cut", f"«{txt}»", ws[i]["s"], ws[j - 1]["e"], c)
            else:
                add("hesitation", "review", f"«{txt}» — no room to cut", ws[i]["s"], ws[j - 1]["e"])
            i = j
        else:
            i += 1

    # restarts: the first attempt of a phrase said again shortly after
    toks = [(k, T.norm(w["w"])) for k, w in enumerate(ws) if not T.is_filler(w["w"])]
    seen_until = -1
    for a in range(len(toks)):
        if toks[a][0] <= seen_until:
            continue
        best = None
        for b in range(a + 1, min(len(toks), a + 12)):
            if ws[toks[b][0]]["s"] - ws[toks[a][0]]["s"] > 8:
                break
            n = 0
            while b + n < len(toks) and a + n < b and toks[a + n][1] == toks[b + n][1]:
                n += 1
            between = b - (a + n)
            long_one = n == 1 and len(toks[a][1]) >= 5 and b == a + 1  # «είναι είναι», not two «είναι» apart
            if (n >= 2 or long_one) and between <= 4 and (best is None or n > best[1]):
                best = (b, n)
        if best:
            b, n = best
            i0, j0 = toks[a][0], toks[b][0]
            said = " ".join(w["w"] for w in ws[i0:j0])
            dip0 = onset_before(db, lv, ws[i0]["s"]) if i0 > 0 else (frm, frm)
            dip1 = onset_before(db, lv, ws[j0]["s"])
            if dip0 and dip1 and dip1[1] - dip0[1] >= 0.3:
                # air stays inside the dips: never into the word before or after
                c0 = frm if i0 == 0 else max(dip0[0], dip0[1] - pad)
                c1 = max(dip1[0], dip1[1] - pad)
                c0 = min(c0, dip0[1] - 0.03) if i0 else c0
                # suggested only: a restart is usually said in one breath («πηγαίνει πάνω από… πετάει, πάει πάνω
                # από» — no dip between the words), and whisper's word times are ±1 word there, so a cut at a
                # word edge can split a syllable. Look at the sheet; set "fix": "cut" when the edges sit in dips.
                out.append({"kind": "restart", "fix": "review", "why": f"«{said}» said again — suggested cut "
                            f"{c0:.2f}–{c1:.2f}, check the dips", "start": round(ws[i0]["s"], 2), "end": round(ws[j0]["s"], 2),
                            "cut": [round(c0, 2), round(c1, 2)]})
            else:
                add("restart", "review", f"«{said}» said again — no clean dip to cut at", ws[i0]["s"], ws[j0]["s"])
            seen_until = j0 - 1

    # opening soft filler («Λοιπόν, …» as the first word of the take)
    # (only a word that STARTS inside the take — one whose whisper span merely reaches in isn't the opener)
    first = next((k for k, w in enumerate(ws) if not T.is_filler(w["w"]) and w["s"] >= frm - 0.05), None)
    if first is not None and T.norm(ws[first]["w"]) in T.SOFT_FILLERS and first + 1 < len(ws):
        # a real word used as a filler: whisper can't split it from the next word reliably («Ουσιαστικά, το»
        # glued — an automatic cut ate «το»), so it is only reported; cut by hand after looking at the sheet
        add("soft-filler", "review", f"take opens with «{ws[first]['w']}»", ws[first]["s"], ws[first]["e"])
    for w in ws[(first or 0) + 1:]:
        v = voiced(db, lv, w["s"], w["e"])
        if T.norm(w["w"]) in T.SOFT_FILLERS and v > 1.5 * EXPECT(w["w"]):
            add("soft-filler", "review", f"«{w['w']}» drawn out as a filler ({v:.1f} s voiced)", w["s"], w["e"])

    # noise events: a whole voice-level stretch that is mostly noise, not voice — a throat-clear, cough, breath
    # into the mic, a bump. Whisper often labels it «Εμ» and/or stretches the next word over it, so it is found
    # from the sound: median spectral flatness of the stretch's loud 50 ms frames ≥ NOISE_FLAT (speech stretches
    # stay ≤ 0.27 — a σ/ξ is noisy but short inside a voiced word; 20261215: throat-clear 0.33, speech 0.05–0.27)
    noise_spans = []
    if flat is not None:
        regs = []
        for rs, re_ in sorted(A.voice_regions(db, lv)):
            if regs and rs <= regs[-1][1]:
                regs[-1][1] = max(regs[-1][1], re_)
            else:
                regs.append([rs, re_])
        for k, (rs, re_) in enumerate(regs):
            if re_ <= frm or rs >= to or not 0.15 <= re_ - rs <= 1.5:
                continue
            fr = [i for i in range(int(rs / 0.05), min(len(flat), int(re_ / 0.05)))
                  if db[int(i * 0.05 / A.HOP): int((i + 1) * 0.05 / A.HOP)].max() >= lv.voice]
            if not fr or float(np.median(flat[fr])) < NOISE_FLAT:
                continue
            prev_end = regs[k - 1][1] if k > 0 else None
            next_on = regs[k + 1][0] if k + 1 < len(regs) else None
            a = frm if prev_end is None or prev_end <= frm else max(rs - pad, prev_end + 0.05)
            b = to if next_on is None or next_on >= to else min(re_ + pad, next_on - 0.05)
            why = f"noise {re_ - rs:.1f} s (throat / cough / breath; flatness {float(np.median(flat[fr])):.2f})"
            noise_spans.append((rs, re_))
            if b - a >= 0.15 and a <= rs + 0.02 and b >= re_ - 0.02:
                add("noise", "cut", why, rs, re_, (max(a, frm), min(b, to)))
            else:
                add("noise", "review", why + " — touches speech", rs, re_)

    # held sounds: one vowel/hum kept steady ≥ 0.3 s — «εεε», «ααα», «εμμ», a drawn-out word end («καιιι»,
    # «τααα»). Found from the sound (_audio.held_runs), whisper usually doesn't write them. Standalone (a voice
    # stretch that is mostly the hold) → cut whole; at the take's start → `from` moves past it; held at the end
    # of a word → trimmed: the word keeps HOLD_KEEP s of its vowel, the rest goes (the kit fades 2 frames at
    # every cut edge, so a cut inside a vowel doesn't click)
    if audio is not None:
        regs = []
        for rs, re_ in sorted(A.voice_regions(db, lv)):
            if regs and rs <= regs[-1][1]:
                regs[-1][1] = max(regs[-1][1], re_)
            else:
                regs.append([rs, re_])
        for hs, he in A.held_runs(audio, db, lv, frm, to):
            if any(n0 < he and n1 > hs for n0, n1 in noise_spans):
                continue
            reg = next((r for r in regs if r[0] - 0.05 <= hs and he <= r[1] + 0.05), None)
            near = " ".join(w["w"] for w in ws if w["s"] < he + 0.1 and w["e"] > hs - 0.1)
            why = f"held sound {he - hs:.1f} s (εεε / drawn vowel) near «{near}»"
            k = regs.index(reg) if reg else -1
            if reg and (he - hs) >= 0.7 * (reg[1] - reg[0]):              # standalone «εεε»
                a = frm if reg[0] <= frm + 0.05 else max(reg[0] - pad, regs[k - 1][1] + 0.05 if k > 0 else reg[0] - pad)
                b = to if reg[1] >= to - 0.05 else min(reg[1] + pad, regs[k + 1][0] - 0.05 if k + 1 < len(regs) else reg[1] + pad)
                add("held", "cut", why + " — on its own", hs, he, (max(a, frm), min(b, to)))
            elif hs <= frm + 0.3:                                          # «εεε» glued to the first word
                dip = A.word_dip(db, he, window=0.12) or he
                add("held", "cut", why + " — at the take's start", hs, he, (frm, dip), start_in_word=True)
            else:                                                           # drawn-out end of a word
                add("held", "cut", why + " — trimmed to a natural vowel", hs, he, (hs + HOLD_KEEP, he), inside=True)

    # sound with no word on it
    for s, e in A.voice_regions(db, lv):
        if e < frm or s > to or e - s < 0.2:
            continue
        s, e = max(s, frm), min(e, to)
        if any(w["s"] - 0.08 < e and w["e"] + 0.08 > s for w in ws) or any(n0 < e and n1 > s for n0, n1 in noise_spans):
            continue
        prev = [w for w in ws if w["e"] <= s]
        nxt = [w for w in ws if w["s"] >= e]
        if e - s <= 0.8 and prev and nxt:
            a, b = A.speech_end_after(db, prev[-1]["e"], lv), onset_at(db, lv, nxt[0]["s"], nxt[0]["e"])
            c = (max(a + 0.08, s - pad), min(b - 0.08, e + pad))
            add("hidden", "cut" if c[1] - c[0] >= 0.15 else "review", f"{e - s:.1f} s of voice with no word", s, e,
                c if c[1] - c[0] >= 0.15 else None)
        else:
            add("hidden", "review", f"{e - s:.1f} s of voice with no word (missed words?)", s, e)

    # drawn-out words, low confidence
    for w in ws:
        if T.is_filler(w["w"]) or T.norm(w["w"]) in T.SOFT_FILLERS:
            continue
        v = voiced(db, lv, w["s"], w["e"])
        if v >= 0.7 and v >= 2.2 * EXPECT(w["w"]):
            add("drawn", "review", f"«{w['w']}» {v:.1f} s voiced (normal ~{EXPECT(w['w']):.1f} s)", w["s"], w["e"])
        if w.get("p") is not None and w["p"] < 0.4:
            add("unsure", "review", f"«{w['w']}» p={w['p']:.2f}", w["s"], w["e"])
    return out


# ── visual checks ───────────────────────────────────────────────────────────────────────────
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
    faces = np.array([len(_face.detectMultiScale(f, 1.15, 5, minSize=(width // 7, width // 7))) > 0 for f in fr])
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
    ap.add_argument("media", nargs="?", type=Path, help="one media file (instead of --takes)")
    ap.add_argument("--takes", type=Path, help="takes.js from make_takes.py")
    ap.add_argument("--transcripts", type=Path, required=True)
    ap.add_argument("--out", type=Path, help="flaws.json (default: next to the transcripts)")
    ap.add_argument("--sheet", type=Path, help="folder for flaws_p*.jpg (default: no sheet)")
    ap.add_argument("--codes", help="only these takes, comma-separated")
    ap.add_argument("--from", dest="t_from", type=float, default=0.0)
    ap.add_argument("--to", dest="t_to", type=float)
    ap.add_argument("--pad", type=float, default=0.2, help="air kept on each side of a cut (s)")
    ap.add_argument("--no-visual", action="store_true")
    a = ap.parse_args()
    if not a.takes and not a.media:
        ap.error("give --takes <takes.js> or a media file")
    transcripts = json.loads(a.transcripts.read_text(encoding="utf-8"))
    if a.takes:
        takes = load_takes(a.takes)
        if a.codes:
            keep = set(a.codes.split(","))
            takes = [t for t in takes if t["code"] in keep]
    else:
        dur = F.probe(a.media)["dur"]
        takes = [{"code": a.media.stem, "src": a.media.stem, "from": a.t_from, "to": a.t_to or dur, "cuts": [], "media": a.media}]

    envs, words_cache, flats, audios = {}, {}, {}, {}

    def db_of(media):
        if media not in envs:
            au = A.load_audio(media)
            db = A.envelope_db(au)
            envs[media] = (db, A.Levels(db))
            flats[media] = A.flatness(au)
            audios[media] = au
        return envs[media]

    def words_of(media):
        if media not in words_cache:
            words_cache[media] = words_for(transcripts, media)[0]
        return words_cache[media]

    if not any(e.get("fillers") for e in transcripts.values()):
        print("  ⚠ transcripts made without the filler prompt — hesitations whisper dropped show up only as "
              "'hidden' sounds; transcribe.py --force on the kept takes finds more", file=sys.stderr)
    flaws = []
    for t in takes:
        db, lv = db_of(t["media"])
        found = audio_flaws(t, words_of(t["media"]), db, lv, a.pad, flats[t["media"]], audios[t["media"]])
        if not a.no_visual:
            found += visual_flaws(t)
        for f in found:
            if any(c0 <= f["start"] and f["end"] <= c1 for c0, c1 in t["cuts"]):
                continue  # already inside a pause cut
            flaws.append({"code": t["code"], "src": t["src"], **f, "_media": t["media"]})
    flaws.sort(key=lambda f: ([t["code"] for t in takes].index(f["code"]), f["start"]))

    for f in flaws:
        cut = f"  cut {f['cut'][0]:.2f}–{f['cut'][1]:.2f}" if f.get("cut") else ""
        print(f"  {'✂' if f['fix'] == 'cut' else '?'} {f['code']:<6} {f['start']:7.2f}–{f['end']:<7.2f} {f['kind']:<11} {f['why']}{cut}")
    out = a.out or a.transcripts.with_name("flaws.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    # entries decided by hand ("manual": true) survive a re-scan
    manual = [f for f in json.loads(out.read_text(encoding="utf-8"))] if out.exists() else []
    flaws = [f for f in manual if f.get("manual")] + flaws
    out.write_text(json.dumps([{k: v for k, v in f.items() if k != "_media"} for f in flaws], ensure_ascii=False, indent=1) + "\n",
                   encoding="utf-8")
    if a.sheet and flaws:
        for p in sheet(flaws, db_of, words_of, a.sheet):
            print(f"  sheet {p}")
    n_cut = sum(f["fix"] == "cut" for f in flaws)
    print(f"✓ {len(flaws)} flaw(s): {n_cut} to cut, {len(flaws) - n_cut} to review → {out}")


if __name__ == "__main__":
    main()
