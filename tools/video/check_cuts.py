#!/usr/bin/env python3
"""
check_cuts.py — verify (and optionally fix) every cut boundary near speech in
a composition, measured against the real audio, so no syllable gets clipped.

Checks, as the composition will actually play them (frame rounding and
playback speed included):
  * shot lists  (takes.js, hand-built ReelVideo_*.jsx: `const MEDIA = "..."` +
    `{ src: "...", from: X, to: Y, ... }` entries)
      start: `from` must sit >= MIN_MARGIN before the voice onset (soft σ/φ/θ
             onsets included)
      pause cuts (`cuts: [[a, b], ...]` from make_takes.py): each part of the
             take is checked like a shot — speech must have decayed at `a`
             and must not have started at `b`
      end:   `to` must sit >= MIN_MARGIN after the voice has fully decayed
             (`midEnd: true` on a shot = a deliberate cut inside continuous speech,
             e.g. dropping the rest of a sentence: never moved, only its words are checked;
             `midStart: true` = the same for a start in the dip between two touching words)
  * words: with a transcripts.json (transcribe.py) next to the media folder, no edge — not even a deliberate
      midStart/midEnd one — may fall inside a word (20261215: «drone», «είναι», «ύψος»); hesitations don't count
  * flow, one `?` row each: `end` stops while the voice goes on (fine only when the next take in --order continues it),
      `air` too little quiet after the last word, `gap` a pause ≥ 0.3 s left open, `jump` a cut that drops words
  * a composition file next to a takes.js is checked through that takes.js

Usage:
  tools/video/check_cuts.py <file.jsx|takes.js> [...]          # problems only, exit 1 if any cut clips speech
  tools/video/check_cuts.py <file> --fix                       # rewrite clipped from/to/cuts, then check again
  tools/video/check_cuts.py <file> --all                       # also check shots without `subs:`
  (--fix moves only edges that clip speech, to the air _takes.py sets; an edge that passes stays where it is,
   closed pauses and `trims` included)
Speed: a shot's `speed:`, else TALK_SPEED found next to the file, else 1.0. fps: `export const FPS` in the
takes.js, else 30. A cut must clear the voice by 0.06 s.
"""
import argparse
import contextlib
import io
import math
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _venv  # noqa: E402,F401  (re-exec under .venv)
import _heavy  # noqa: E402

import numpy as np  # noqa: E402

import _audio as A  # noqa: E402
import _takes as TK  # noqa: E402
import _text as T  # noqa: E402



class Ctx:
    def __init__(self, args):
        self.args = args
        self.envs = {}
        self.trans = {}
        self.failed = 0
        self.checked = 0
        self.warned = 0

    def entry(self, clip):
        """The clip's transcripts.json entry (given, or the one next to its media folder); None if there is none."""
        tj = self.args.transcripts or clip.parent.parent / "transcripts.json"
        if tj not in self.trans:
            self.trans[tj] = json.loads(tj.read_text(encoding="utf-8")) if tj.exists() else {}
        return TK.clip_entry(self.trans[tj], clip.stem)

    def words(self, clip):
        """[(word, start, end)] to judge cuts by, hesitations left out; [] unless the times are Cohere's (exact)."""
        e = self.entry(clip)
        return [(w["w"], w["s"], w["e"]) for w in e["words"] if not T.is_filler(w["w"])] if e and e.get("model") == "cohere" else []

    def env(self, path):
        if path not in self.envs:
            db = A.file_envelope(path)
            self.envs[path] = (db, A.Levels(db))
        return self.envs[path]

    def warn(self, label, msg):
        self.warned += 1
        print(f"  ?  {label:<28} {msg}")

    def report(self, ok, label, msg):
        self.checked += 1
        if not ok:
            self.failed += 1
            print(f"  ✗  {label:<28} {msg}")


def js_round(x):
    """Math.round (half up) — Python's round() is half-to-even, so e.g.
    from=0.55 → 16.5 frames is 17 in the composition but 16 in round()."""
    return math.floor(x + 0.5)


def fmt(x):
    s = f"{x:.2f}"
    return s


# ── shot lists (takes.js / hand-built reels) ────────────────────────────────

def detect_speed(path):
    for f in [path, *sorted(path.parent.glob("*.jsx"))]:
        m = re.search(r"const TALK_SPEED\s*=\s*([\d.]+)", f.read_text(encoding="utf-8"))
        if m:
            return float(m.group(1))
    return 1.0


def check_shots(path, text, ctx):
    a = ctx.args
    media = a.media or TK.media_dir(text)
    default_speed = a.speed if a.speed else detect_speed(path)
    mf = re.search(r"export const FPS\s*=\s*(\d+)", text)  # make_takes.py writes the media's rate
    ctx.fps = a.fps or (int(mf.group(1)) if mf else 30)
    TK.warn_unread(text, path.parent.name)
    edits = []
    for sm in TK.SHOT_RE.finditer(text):
        rest = sm.group("rest")
        if "subs:" not in rest and not a.all:
            continue
        if "img:" in rest:
            continue
        src, frm, to = sm.group("src"), float(sm.group("from")), float(sm.group("to"))
        spm = re.search(r"speed:\s*([\d.]+)", rest)
        speed = float(spm.group(1)) if spm else default_speed
        clip = TK.media_file(media, src)
        if clip is None:
            ctx.warn(src, f"media file not found in {media} — skipped")
            continue
        db, lv = ctx.env(clip)
        # pause cuts (`cuts: [[a, b], ...]`, make_takes.py) split the take into
        # parts played back to back: every part's start and end is a cut edge.
        # bounds = [(value, text span)] in play order: from, a1, b1, a2, b2, ..., to
        # trims (`trims: [[a, b]]`, find_flaws held sounds) cut INSIDE a held vowel on purpose: played like cuts,
        # their edges are reported but never moved (the listening check still hears them)
        gaps = []
        for regex, kind in ((TK.CUTS_RE, "cut"), (TK.TRIMS_RE, "trim")):
            gm = regex.search(rest)
            if gm:
                base = sm.start("rest") + gm.start("body")
                nums = [(float(nm.group()), (base + nm.start(), base + nm.end())) for nm in TK.NUM_RE.finditer(gm.group("body"))]
                if len(nums) % 2:
                    ctx.warn(src, f"{kind}s: needs [start, end] pairs — skipped")
                    nums = []
                gaps += [(nums[i], nums[i + 1], kind) for i in range(0, len(nums), 2)]
        gaps.sort(key=lambda g: g[0][0])
        bounds = [(frm, sm.span("from"))] + [b for g in gaps for b in g[:2]] + [(to, sm.span("to"))]
        trim_after = {2 * k + 1 for k, g in enumerate(gaps) if g[2] == "trim"}  # bound index of a trim's start
        n_parts = len(bounds) // 2
        for i in range(n_parts):
            (p_from, from_span), (p_to, to_span) = bounds[2 * i], bounds[2 * i + 1]
            label = src if n_parts == 1 else f"{src} [{i + 1}/{n_parts}]"
            what_from = "from" if i == 0 else "cut end"
            what_to = "to" if i == n_parts - 1 else "cut start"
            mid_end = (i == n_parts - 1 and re.search(r"\bmidEnd:\s*true", rest) is not None) or (2 * i + 1) in trim_after
            mid_start = (i == 0 and re.search(r"\bmidStart:\s*true", rest) is not None) or (2 * i - 1) in trim_after
            edits += check_part(ctx, db, lv, label, p_from, p_to, speed, from_span, to_span, what_from, what_to, mid_end, mid_start, ctx.words(clip))
            # no edge may split a word — deliberate mid-sentence edges included; a trim cuts inside a held vowel on purpose
            for t, what, trimmed in ((p_from, what_from, 2 * i - 1 in trim_after), (p_to, what_to, 2 * i + 1 in trim_after)):
                for w, ws, we in [] if trimmed else ctx.words(clip):
                    tol = min(WORD_TOL, 0.35 * (we - ws))
                    if ws + EARLY + tol < t < we - tol:
                        ctx.report(False, label, f"{what}={fmt(t)} cuts «{w}» in half ({ws:.2f}–{we:.2f})")
    return edits


def check_flow(path, ctx):
    """A cut can clip nothing and still sound wrong. Per take, in the order played: `end` (the voice goes on right after),
    `air` (the picture jumps on the last syllable), `gap` (a pause left open), `jump` (a cut that drops words)."""
    a = ctx.args
    takes = {t["code"]: t for t in TK.load(path) if "volume: 0," not in t["rest"] and "subs:" in t["rest"]}
    order = [c for c in (a.order or "").split(",") if c in takes] or list(takes)
    folder = a.media or TK.media_dir(path.read_text(encoding="utf-8"))
    for i, code in enumerate(order):
        t = takes[code]
        src, t0, t1 = t["src"], t["from"], t["to"]
        clip = TK.media_file(folder, src)
        words = ctx.words(clip) if clip else []
        played = [w for w in words if t0 <= (w[1] + w[2]) / 2 <= t1]
        if not played:
            continue
        db, lv = ctx.env(clip)
        nxt = takes[order[i + 1]] if i + 1 < len(order) else None
        goes_on = nxt and nxt["src"] == src and abs(nxt["from"] - t1) < 0.12
        after = next((w for w in words if w[1] >= played[-1][1] and w not in played), None)
        if after and not goes_on and after[1] - played[-1][2] < 0.25:
            ctx.warn(code, f"end   stops at «{played[-1][0]}», the voice goes on: «{after[0]}» {after[1] - played[-1][2]:.2f} s later")
        seg = db[int(t0 * 100): int(t1 * 100)]
        tail = (len(seg) - 1 - np.where(seg >= np.percentile(seg, 85) - TK.QUIET_DB)[0][-1]) / 100
        if not goes_on and tail < 0.12 and "midEnd: true" not in t["rest"]:
            ctx.warn(code, f"air   {tail:.2f} s of quiet after the last sound")
        for x, y in t["gaps"]:
            lost = [w[0] for w in words if x <= (w[1] + w[2]) / 2 <= y]
            if lost:
                ctx.warn(code, f"jump  {x}-{y} drops «{' '.join(lost)}»")
        for s, e, heard in TK.quiet_gaps(db, lv, t0, t1, t["gaps"]):
            ctx.warn(code, f"gap   {s:.2f}-{e:.2f} plays {heard:.2f} s of quiet")


def check_part(ctx, db, lv, label, frm, to, speed, from_span, to_span, what_from="from", what_to="to", mid_end=False,
               mid_start=False, words=()):
    """One played stretch of a take: `frm` must sit before the voice onset,
    `to` after the voice has decayed (as played: frame rounding + speed)."""
    a = ctx.args
    fps = ctx.fps
    edits = []
    # as played: startFrom = round(from*fps); durF = round((to-from)/speed*fps)
    eff_from = js_round(frm * fps) / fps
    dur_f = js_round((to - frm) / speed * fps)
    eff_to = eff_from + dur_f * speed / fps

    onset, mid = A.speech_start_at(db, eff_from, lv)
    if mid_start:
        # `midStart: true` = a deliberate start in the dip between two touching words (make_takes word_dip):
        # moving it earlier would bring the previous word's tail back (20261215 P2 «…ύψος. Δηλαδή»)
        onset = None
        mid = False
    if mid and what_from == "cut end":
        # a pause cut that ends after the next word has begun eats its first syllable — never deliberate
        # (20261215: an «εεε» cut ran into «είναι» and dropped it): move the cut end back before that onset
        new = A.cut_before(db, lv, onset, TK.KEEP / 2)
        far = abs(new - frm) > MAX_INNER
        ctx.report(False, label, f"start cut end={fmt(frm)} plays {eff_from:.3f}  inside speech that began {onset:.2f}  → "
                   + (BY_HAND if far else f"cut end={fmt(new)}"))
        if not far:
            edits.append((*from_span, new))
    elif mid:
        ctx.warn(label, f"start {what_from}={fmt(frm)} plays {eff_from:.3f}  inside speech that began {onset:.2f} — deliberate mid-sentence cut?")
    elif onset is not None:
        margin = onset - eff_from
        ok = margin >= a.margin - 1e-9
        msg = f"start {what_from}={fmt(frm)} plays {eff_from:.3f}  voice {onset:.2f}  margin {margin*1000:+.0f}ms"
        if not ok and eff_from <= 0.02 and A.clipped_start(db, lv) is not None:
            # audio alone can't tell a cut word from one that starts on the first frame
            msg += "  → recording starts on sound, no room before the first word — listen; drop the take only if it's cut"
        elif not ok:
            new = A.cut_before(db, lv, onset, TK.LEAD if what_from == "from" else TK.KEEP / 2)
            for _ in range(30):  # same rounding guard as the end fix
                if onset - js_round(new * fps) / fps >= a.margin - 1e-9 or new <= 0:
                    break
                new = max(0.0, round(new - 0.01, 2))
            if new <= 0 and eff_from <= 0.02:  # already at the file's first frame
                msg += f"  → only {onset*1000:.0f} ms before the voice in the recording itself — listen to the first word"
            else:
                msg += f"  → {what_from}={fmt(new)}"
                edits.append((*from_span, new))
        ctx.report(ok, label, msg)

    if mid_end:
        return edits
    tail = A.speech_end_after(db, to, lv)
    margin = eff_to - tail
    last = max((w[2] for w in words if frm < w[2] and w[1] < eff_to), default=None)
    # the last word was over long ago: what still sounds is the room (a click, a chair, the drone), not a voice
    ok = margin >= a.margin - 1e-9 or (last is not None and eff_to - last >= WORD_OVER)
    msg = f"end   {what_to}={fmt(to)}  plays {eff_to:.3f}  voice decays {tail:.2f}  margin {margin*1000:+.0f}ms"
    if not ok:
        file_end = len(db) / 100
        new = A.cut_after(db, lv, tail, TK.TAIL if what_to == "to" else TK.KEEP / 2)
        # keep the rounded play end past the tail too: frame rounding at
        # speed != 1 can land the played end short of `new`, so nudge until
        # the simulated play end clears the margin (max +0.3s).
        for _ in range(30):
            played = eff_from + js_round((new - frm) / speed * fps) * speed / fps
            if played - tail >= a.margin - 1e-9:
                break
            new = round(new + 0.01, 2)
        new = min(new, math.floor(file_end * 100) / 100)  # never past the recording: it would freeze
        if what_to == "cut start" and abs(new - to) > MAX_INNER:
            msg += f"  → {BY_HAND}"
        else:
            msg += f"  → {what_to}={fmt(new)}"
            edits.append((*to_span, new))
    ctx.report(ok, label, msg)
    return edits


def check_file(path, ctx):
    text = path.read_text(encoding="utf-8")
    if TK.MEDIA_RE.search(text) and TK.SHOT_RE.search(text):
        edits = check_shots(path, text, ctx)
        if edits and ctx.args.fix:
            for s, e, val in sorted(edits, reverse=True):
                text = text[:s] + f"{val:g}" + text[e:]
            path.write_text(text, encoding="utf-8")
            print(f"  fixed {len(edits)} boundary value(s) in {path}")
        return edits
    takes = path.parent / "takes.js"
    if takes.exists() and takes != path:
        return check_file(takes, ctx)
    print(f"{path}: no shot list (MEDIA + {{src, from, to}}) or takes.js found — nothing to check")
    return []


EARLY = 0.045     # Cohere starts a word this much before its first sound (median)
WORD_TOL = 0.1    # word times are good to this (s): on 65 words, every end cut 0.2 s short was caught, 97 % of good ones passed
WORD_OVER = 0.25  # an end this long after the last word can't clip it, whatever the sound does (s)
MARGIN = 0.06     # min clearance cut↔voice (s)
MAX_INNER = TK.KEEP / 2  # --fix moves a pause cut's edge at most this far: further = it would play the closed pause again
BY_HAND = "not moved (it would reopen the pause): a deliberate cut in a fading vowel or a dropped phrase belongs in `trims`"


def run(files, fix=False, all_=False, order=None, media=None, transcripts=None):
    """Check files (and fix, then check again); True if no cut clips speech. media/transcripts: instead of the
    takes.js MEDIA folder and the transcripts.json next to it (make_takes.py runs before the media are prepped)."""
    args = argparse.Namespace(fix=fix, all=all_, order=order, media=media, transcripts=transcripts, margin=MARGIN, speed=None, fps=None)
    ctx = Ctx(args)
    if fix:
        with contextlib.redirect_stdout(io.StringIO()):
            fixed = 0
            for _ in range(3):  # a moved edge can uncover the next sound
                n = sum(len(check_file(f, ctx) or []) for f in files)
                fixed += n
                if not n:
                    break
        if fixed:
            print(f"  moved {fixed} edge(s) that clipped speech")
        args.fix, ctx.failed, ctx.checked, ctx.warned = False, 0, 0, 0
    for f in files:
        check_file(f, ctx)
        takes = f if f.name == "takes.js" else f.parent / "takes.js"
        if takes.exists():
            check_flow(takes, ctx)
    print(f"{'✗' if ctx.failed else '✓'} {ctx.checked} edges checked, {ctx.failed} clip speech" + (f", {ctx.warned} to look at" if ctx.warned else ""))
    return not ctx.failed


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("files", nargs="+", type=Path)
    p.add_argument("--fix", action="store_true", help="move the boundaries that clip speech (nothing else)")
    p.add_argument("--all", action="store_true", help="also check shots without subs: (b-roll with audio)")
    p.add_argument("--order", help="take codes as played, comma-separated (default: takes.js order)")
    a = p.parse_args()
    _heavy.heavy()  # one heavy job at a time on this machine
    files = [f.resolve() for f in a.files]
    for f in files:
        if not f.exists():
            sys.exit(f"error: {f} not found")
    sys.exit(0 if run(files, fix=a.fix, all_=a.all, order=a.order) else 1)


if __name__ == "__main__":
    main()
