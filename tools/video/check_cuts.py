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
             e.g. dropping the rest of a sentence: its end is reported, never fixed)
  * a composition file next to a takes.js is checked through that takes.js

Usage:
  tools/video/check_cuts.py <file.jsx|takes.js> [...]          # report, exit 1 if any cut clips speech
  tools/video/check_cuts.py <file> --fix                       # rewrite clipped from/to/cuts in place
  tools/video/check_cuts.py <file> --all                       # also check shots without `subs:`
Options: --speed S (default: shot speed, else TALK_SPEED found next to the
file, else 1.0), --fps (default: `export const FPS` in the file, else 30), --margin 0.06, --pad 0.08
"""
import argparse
import math
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _venv  # noqa: E402,F401  (re-exec under .venv)

import _audio as A  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
SHOT_RE = re.compile(
    r'\{\s*src:\s*"(?P<src>[^"]+)",\s*from:\s*(?P<from>[\d.]+),\s*to:\s*(?P<to>[\d.]+)(?P<rest>[^}]*)\}'
)
CUTS_RE = re.compile(r"\bcuts:\s*\[(?P<body>(?:\s*\[[^\]]*\]\s*,?)*)\s*\]")
NUM_RE = re.compile(r"[\d.]+")


class Ctx:
    def __init__(self, args):
        self.args = args
        self.envs = {}
        self.failed = 0
        self.checked = 0
        self.warned = 0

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
        print(f"  {'✓' if ok else '✗'}  {label:<28} {msg}")


def js_round(x):
    """Math.round (half up) — Python's round() is half-to-even, so e.g.
    from=0.55 → 16.5 frames is 17 in the composition but 16 in round()."""
    return math.floor(x + 0.5)


def fmt(x):
    s = f"{x:.2f}"
    return s


end_fix = A.cut_after
start_fix = A.cut_before


# ── shot lists (takes.js / hand-built reels) ────────────────────────────────

def detect_speed(path):
    for f in [path, *sorted(path.parent.glob("*.jsx"))]:
        m = re.search(r"const TALK_SPEED\s*=\s*([\d.]+)", f.read_text(encoding="utf-8"))
        if m:
            return float(m.group(1))
    return 1.0


def check_shots(path, text, ctx):
    a = ctx.args
    m = re.search(r'const MEDIA\s*=\s*"([^"]+)"', text)
    media = ROOT / "public" / m.group(1)
    default_speed = a.speed if a.speed else detect_speed(path)
    mf = re.search(r"export const FPS\s*=\s*(\d+)", text)  # make_takes.py writes the media's rate
    fps = ctx.fps = a.fps or (int(mf.group(1)) if mf else 30)
    print(f"{path}  (media {m.group(1)}, default speed {default_speed:g}, {fps} fps)")
    edits = []
    for sm in SHOT_RE.finditer(text):
        rest = sm.group("rest")
        if "subs:" not in rest and not a.all:
            continue
        if "img:" in rest:
            continue
        src, frm, to = sm.group("src"), float(sm.group("from")), float(sm.group("to"))
        spm = re.search(r"speed:\s*([\d.]+)", rest)
        speed = float(spm.group(1)) if spm else default_speed
        clip = next((p for p in sorted(media.glob(f"{src}.*")) if p.suffix.lower() in (".mov", ".mp4", ".m4a", ".wav", ".mp3")), None)
        if clip is None:
            ctx.warn(src, f"media file not found in {media} — skipped")
            continue
        db, lv = ctx.env(clip)
        # pause cuts (`cuts: [[a, b], ...]`, make_takes.py) split the take into
        # parts played back to back: every part's start and end is a cut edge.
        # bounds = [(value, text span)] in play order: from, a1, b1, a2, b2, ..., to
        bounds = [(frm, sm.span("from"))]
        cm = CUTS_RE.search(rest)
        if cm:
            base = sm.start("rest") + cm.start("body")
            for nm in NUM_RE.finditer(cm.group("body")):
                bounds.append((float(nm.group()), (base + nm.start(), base + nm.end())))
        bounds.append((to, sm.span("to")))
        if len(bounds) % 2:
            ctx.warn(src, "cuts: needs [start, end] pairs — skipped")
            continue
        n_parts = len(bounds) // 2
        for i in range(n_parts):
            (p_from, from_span), (p_to, to_span) = bounds[2 * i], bounds[2 * i + 1]
            label = src if n_parts == 1 else f"{src} [{i + 1}/{n_parts}]"
            what_from = "from" if i == 0 else "cut end"
            what_to = "to" if i == n_parts - 1 else "cut start"
            mid_end = i == n_parts - 1 and re.search(r"\bmidEnd:\s*true", rest) is not None
            edits += check_part(ctx, db, lv, label, p_from, p_to, speed, from_span, to_span, what_from, what_to, mid_end)
    return edits


def check_part(ctx, db, lv, label, frm, to, speed, from_span, to_span, what_from="from", what_to="to", mid_end=False):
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
    if mid:
        ctx.warn(label, f"start {what_from}={fmt(frm)} plays {eff_from:.3f}  inside speech that began {onset:.2f} — deliberate mid-sentence cut?")
    elif onset is not None:
        margin = onset - eff_from
        ok = margin >= a.margin - 1e-9
        msg = f"start {what_from}={fmt(frm)} plays {eff_from:.3f}  voice {onset:.2f}  margin {margin*1000:+.0f}ms"
        if not ok and eff_from <= 0.02 and A.clipped_start(db, lv) is not None:
            # audio alone can't tell a cut word from one that starts on the first frame
            msg += "  → recording starts on sound, no room before the first word — listen; drop the take only if it's cut"
        elif not ok:
            new = start_fix(db, lv, onset, a.pad)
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
        ctx.warn(label, f"end   {what_to}={fmt(to)} plays {eff_to:.3f}  midEnd: deliberate cut inside speech — not checked, listen to it")
        return edits
    tail = A.speech_end_after(db, to, lv)
    margin = eff_to - tail
    ok = margin >= a.margin - 1e-9
    msg = f"end   {what_to}={fmt(to)}  plays {eff_to:.3f}  voice decays {tail:.2f}  margin {margin*1000:+.0f}ms"
    if not ok:
        new = end_fix(db, lv, tail, a.pad)
        # keep the rounded play end past the tail too: frame rounding at
        # speed != 1 can land the played end short of `new`, so nudge until
        # the simulated play end clears the margin (max +0.3s).
        for _ in range(30):
            played = eff_from + js_round((new - frm) / speed * fps) * speed / fps
            if played - tail >= a.margin - 1e-9:
                break
            new = round(new + 0.01, 2)
        msg += f"  → {what_to}={fmt(new)}"
        edits.append((*to_span, new))
    ctx.report(ok, label, msg)
    return edits


def check_file(path, ctx):
    text = path.read_text(encoding="utf-8")
    if re.search(r'const MEDIA\s*=\s*"', text) and SHOT_RE.search(text):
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


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("files", nargs="+", type=Path)
    p.add_argument("--fix", action="store_true", help="rewrite clipped boundaries in place")
    p.add_argument("--all", action="store_true", help="also check shots without subs: (b-roll with audio)")
    p.add_argument("--speed", type=float, default=None, help="default playback speed for shots without speed:")
    p.add_argument("--fps", type=int, default=None, help="composition fps (default: FPS exported by the takes.js, else 30)")
    p.add_argument("--margin", type=float, default=0.06, help="min clearance between cut and voice (s)")
    p.add_argument("--pad", type=float, default=0.08, help="clearance --fix leaves (s)")
    args = p.parse_args()
    ctx = Ctx(args)
    for f in args.files:
        f = f if f.is_absolute() else (Path.cwd() / f)
        if not f.exists():
            sys.exit(f"error: {f} not found")
        check_file(f.resolve(), ctx)
    print(f"{ctx.checked} boundary check(s), {ctx.failed} clip speech" + (f", {ctx.warned} skipped" if ctx.warned else ""))
    if ctx.failed and not args.fix:
        print("rerun with --fix to move the clipped boundaries")
        sys.exit(1)


if __name__ == "__main__":
    main()
