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
             e.g. dropping the rest of a sentence: its end is reported, never fixed;
             `midStart: true` = the same for a start in the dip between two touching words)
  * words: with a forced-aligned transcripts.json (transcribe.py) next to the media folder, no edge — not
      even a deliberate midStart/midEnd one — may fall inside a word (20261215: «drone», «είναι», «ύψος»)
  * listening (automatic with a forced-aligned transcript): the start and end of every played part, as cut
      (Greek CTC model, ~50 ms per edge),
      and the words it hears must match the take's words — a missing last word or a fragment before the
      first one fails (the check that matches what the user hears)
  * a composition file next to a takes.js is checked through that takes.js

Usage:
  tools/video/check_cuts.py <file.jsx|takes.js> [...]          # report, exit 1 if any cut clips speech
  tools/video/check_cuts.py <file> --fix                       # rewrite clipped from/to/cuts in place
  tools/video/check_cuts.py <file> --all                       # also check shots without `subs:`
  (--fix moves only edges that clip speech, to the air _takes.py sets; an edge that passes stays where it is,
   closed pauses and `trims` included)
Speed: a shot's `speed:`, else TALK_SPEED found next to the file, else 1.0. fps: `export const FPS` in the
takes.js, else 30. A cut must clear the voice by 0.06 s.
"""
import argparse
import math
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _venv  # noqa: E402,F401  (re-exec under .venv)
import _heavy  # noqa: E402

import _audio as A  # noqa: E402
import _takes as TK  # noqa: E402



class Ctx:
    def __init__(self, args):
        self.args = args
        self.envs = {}
        self.trans = {}
        self.audios = {}
        self.failed = 0
        self.checked = 0
        self.warned = 0

    def words(self, clip):
        """Forced-aligned words of a clip (transcribe.py) from the transcripts.json next to its media folder:
        [(word, start, end)] of the words the aligner is sure of (score ≥ 0.3); [] if not aligned."""
        tj = clip.parent.parent / "transcripts.json"
        if tj not in self.trans:
            self.trans[tj] = json.loads(tj.read_text(encoding="utf-8")) if tj.exists() else {}
        e = TK.clip_entry(self.trans[tj], clip.stem)
        return [(w["w"], w["s"], w["e"]) for w in e["words"] if w.get("a", 1) >= 0.3] if e and e.get("aligned") else []

    def audio(self, clip):
        if clip not in self.audios:
            self.audios[clip] = A.load_audio(clip)
        return self.audios[clip]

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


# ── shot lists (takes.js / hand-built reels) ────────────────────────────────

def detect_speed(path):
    for f in [path, *sorted(path.parent.glob("*.jsx"))]:
        m = re.search(r"const TALK_SPEED\s*=\s*([\d.]+)", f.read_text(encoding="utf-8"))
        if m:
            return float(m.group(1))
    return 1.0


def _norm(w):
    import unicodedata
    w = unicodedata.normalize("NFD", w.lower())
    return re.sub(r"[^\w]", "", "".join(c for c in w if unicodedata.category(c) != "Mn"))


def _edge_match(heard_words, expected, at_end):
    """Does the expected word sit right AT the start (or end) of what was heard? Letter-level and fuzzy (the CTC
    ear runs words together — «των 50 ευρώ» → «περιντευρω» — and misspells), but at most one stray letter
    before the first word / after the last: «ως δηλαδή» (a fragment of «ύψος») fails, «ο πότε» ≈ «οπότε» passes."""
    import difflib
    import _align as AL
    e = _norm(AL.spell(expected))
    h = _norm("".join(heard_words))
    if not e or not h:
        return True
    cands = [h[-len(e) - k: len(h) - k] for k in (0, 1)] if at_end else [h[k: k + len(e)] for k in (0, 1)]
    return max(difflib.SequenceMatcher(None, c, e).ratio() for c in cands if c) >= 0.6


def listen_part(ctx, clip, label, frm, to, subs, win=1.2):
    """LISTEN to the first and last `win` s of a played part, exactly as cut (the Greek CTC model's
    greedy decode — _align.hear, ~50 ms), and compare with the take's words: the LAST heard word must be the
    last expected word (else the end clips it — 20261215: ending at 27.69 the ear heard «…open source», no
    «drone»), the FIRST heard word one of the first two expected (else a fragment of the previous word, or a
    word the transcript doesn't have, comes first). Prints what it heard: a mismatch can also be a transcript
    error (D1 20261215 really says «αγόρασα λοιπόν ένα drone») — look before changing a cut."""
    import _align as AL
    # expected = what we MEAN to play: the take's subtitle words (subs/<CODE>.json, hesitations already out),
    # placed by their (aligned) times — a word counts for this part if it starts before its end and ends
    # after its start, so a clipped last word stays expected and fails
    exp = [w for w, s_, e_ in subs if s_ < to - 0.05 and e_ > frm + 0.05]
    if not exp:
        return
    audio = ctx.audio(clip)
    head = AL.hear(audio, frm, min(to, frm + win))
    tail = AL.hear(audio, max(frm, to - win), to)
    # start: nothing before the first expected word (a fragment «ως» of «ύψος» shows up as an extra word)
    ok_h = not head or _edge_match(head[:2], exp[0], at_end=False)
    ok_t = not tail or _edge_match(tail[-2:], exp[-1], at_end=True)
    ctx.report(ok_h, label, f"start heard «{' '.join(head[:4]).lower()}…»" + ("" if ok_h else f" — expected «{' '.join(exp[:3])}…»"))
    ctx.report(ok_t, label, f"end heard «…{' '.join(tail[-4:]).lower()}»" + ("" if ok_t else f" — expected «…{' '.join(exp[-3:])}» (last word clipped?)"))


def sub_words(takes_path, rest):
    """[(word, start, end)] of a take's subtitles (subs/<CODE>.json next to takes.js), [] if none."""
    m = re.search(r'subs:\s*"([^"]+)"', rest)
    sp = takes_path.parent / "subs" / f"{m.group(1)}.json" if m else None
    if not sp or not sp.exists():
        return []
    return [(w["word"], w["start"], w["end"]) for c in json.loads(sp.read_text(encoding="utf-8")) for w in c.get("words", [])]


def check_shots(path, text, ctx):
    a = ctx.args
    media = TK.media_dir(text)
    default_speed = a.speed if a.speed else detect_speed(path)
    mf = re.search(r"export const FPS\s*=\s*(\d+)", text)  # make_takes.py writes the media's rate
    fps = ctx.fps = a.fps or (int(mf.group(1)) if mf else 30)
    print(f"{path}  (media {media.relative_to(TK.ROOT / 'public')}, default speed {default_speed:g}, {fps} fps)")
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
            edits += check_part(ctx, db, lv, label, p_from, p_to, speed, from_span, to_span, what_from, what_to, mid_end, mid_start)
            # no edge may split a word — deliberate mid-sentence edges included (aligned words only)
            for w, ws, we in ctx.words(clip):
                for t, what in ((p_from, what_from), (p_to, what_to)):
                    if ws + 0.1 < t < we - 0.1:  # aligned word cores are ±0.1 s: a hint, the listening check decides
                        ctx.warn(label, f"{what}={fmt(t)} may split «{w}» (aligned {ws:.2f}–{we:.2f}) — see what the ear heard below")
            if ctx.words(clip):  # forced-aligned transcript → listen to the edges (the check that matches the ear)
                listen_part(ctx, clip, label, p_from, p_to, sub_words(path, rest))
    return edits


def check_part(ctx, db, lv, label, frm, to, speed, from_span, to_span, what_from="from", what_to="to", mid_end=False,
               mid_start=False):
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
        ctx.warn(label, f"start {what_from}={fmt(frm)} plays {eff_from:.3f}  midStart: deliberate start in a word dip — not checked, listen to it")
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
        ctx.warn(label, f"end   {what_to}={fmt(to)} plays {eff_to:.3f}  midEnd: deliberate cut inside speech — not checked, listen to it")
        return edits
    tail = A.speech_end_after(db, to, lv)
    margin = eff_to - tail
    ok = margin >= a.margin - 1e-9
    msg = f"end   {what_to}={fmt(to)}  plays {eff_to:.3f}  voice decays {tail:.2f}  margin {margin*1000:+.0f}ms"
    if not ok:
        new = A.cut_after(db, lv, tail, TK.TAIL if what_to == "to" else TK.KEEP / 2)
        # keep the rounded play end past the tail too: frame rounding at
        # speed != 1 can land the played end short of `new`, so nudge until
        # the simulated play end clears the margin (max +0.3s).
        for _ in range(30):
            played = eff_from + js_round((new - frm) / speed * fps) * speed / fps
            if played - tail >= a.margin - 1e-9:
                break
            new = round(new + 0.01, 2)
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


MARGIN = 0.06     # min clearance cut↔voice (s)
MAX_INNER = TK.KEEP / 2  # --fix moves a pause cut's edge at most this far: further = it would play the closed pause again
BY_HAND = "not moved (it would reopen the pause): a deliberate cut in a fading vowel or a dropped phrase belongs in `trims`"


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("files", nargs="+", type=Path)
    p.add_argument("--fix", action="store_true", help="move the boundaries that clip speech (nothing else)")
    p.add_argument("--all", action="store_true", help="also check shots without subs: (b-roll with audio)")
    args = p.parse_args()
    _heavy.heavy()  # one heavy job at a time on this machine
    args.margin, args.speed, args.fps = MARGIN, None, None
    ctx = Ctx(args)
    files = []
    for f in args.files:
        f = (f if f.is_absolute() else (Path.cwd() / f)).resolve()
        if not f.exists():
            sys.exit(f"error: {f} not found")
        files.append(f)
    for f in files:
        check_file(f, ctx)
    print(f"{ctx.checked} boundary check(s), {ctx.failed} clip speech" + (f", {ctx.warned} skipped" if ctx.warned else ""))
    if ctx.failed and not args.fix:
        print("rerun with --fix to move the clipped boundaries")
        sys.exit(1)


if __name__ == "__main__":
    main()
