#!/usr/bin/env python3
"""
select_takes.py — match recorded takes to script lines and propose which take
to keep per line (the LAST complete take of each line), as a reviewable TSV.
Nothing is moved or renamed — review the TSV, then run apply_takes.py.

  tools/video/select_takes.py --transcripts <transcripts.json> --script <script.txt> \
      [--takes <dir> ...] --out <keep.tsv> [--review <review.tsv>]

  tools/video/select_takes.py --transcripts <transcripts.json> --out <keep.tsv>   # no-script mode

Inputs
  --transcripts  transcribe.py --out JSON ({file: {created, text, words, ...}})
  --script       text file with one line per take: "<CODE>  <text>", CODE like
                 H1 / P1a / C4 (letters + digit[s] + optional letter); all
                 other lines (headings, [visual: ...] notes, combos) are ignored
  --takes        folders holding the takes (e.g. raw/ and raw/_rejected/);
                 restricts matching to those files. A file already renamed
                 "<CODE>_<name>" is matched back to its transcript "<name>".
                 Default: every take in the transcripts JSON.

Outputs
  keep.tsv     "<CODE>\\t<take stem>" per script line, in script order
  review.tsv   every take: created, take, code, status (keep / reject /
               junk), score, reason, text — read it before applying
  (both also printed; low-confidence matches are marked "?")

How
  * text is normalized (lowercase, Greek accents stripped, punctuation dropped)
    and scored against every line (char + word similarity, plus a bonus for a
    matching opening, since aborted takes are prefixes of the line)
  * takes are aligned to lines in recording order (you record the script top
    to bottom, several takes per line); --any-order drops that constraint
  * hallucinated / empty takes (transcribe.py flags, "Σας ευχαριστώ.", <1.2 s)
    and takes that score below --min-score are junk
  * per line the latest take wins unless it scores --weak-gap (0.3) below the
    line's best take (a garbled or different line parked there), or is incomplete: trailing "..." /
    "," (whisper's mark for trailing off), a restart word at the end
    ("πάμε πάλι", "όχι", "again"), or much shorter than the script line (an aborted prefix; no-script mode: than the line's longest take)
    (an aborted prefix)
  * clipped start: with --takes the audio of every take is checked
    (_audio.clipped_start, "tap record and talk" takes whose capture started
    late). A take with sound in its first 10 ms is rejected only when the
    transcript shows the script's first word lost or mangled («Στείλε μου»
    missing, «Κρατήσεις» heard as «Επιτήσεις», «Πόσα» as «Πώς») — audio alone
    over-flags (a word can start on the first frame and be whole), so those
    are kept and marked "~" (listen to the first word). Quiet at 0 s → fine,
    however tight. The latest CLEAN take wins; --allow-clipped keeps clipped
    takes eligible (marked "!")
  * no --script: takes are clustered by text similarity in recording order
    (codes T01, T02, ...) and the latest complete take of each cluster wins
"""
import argparse
import difflib
import json
import re
import sys
import unicodedata
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _venv  # noqa: E402,F401  (re-exec under .venv: _audio needs numpy)

import _audio as A  # noqa: E402

CODE_RE = re.compile(r"^\s*([A-Za-z]{1,3}\d+[a-z]?)\s+(\S.*?)\s*$")
PREFIX_RE = re.compile(r"^[A-Za-z]{1,3}\d+[a-z]?_(.+)$")
MEDIA_EXT = {".mov", ".mp4", ".m4a", ".wav", ".m4v"}
HALLUCINATIONS = {"σας ευχαριστω", "ευχαριστω", "ευχαριστω πολυ", "υποτιτλοι authorwave",
                  "thank you", "thanks for watching", "thank you for watching"}
RESTART_WORDS = ["παμε παλι", "απο την αρχη", "ξανα", "οχι", "σορυ", "συγγνωμη", "again", "sorry", "no"]


def norm(s):
    s = unicodedata.normalize("NFD", s.lower().replace("ς", "σ"))
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", s)).strip()


def sim(a, b):
    """0..1 similarity of two normalized strings."""
    if not a or not b:
        return 0.0
    ch = difflib.SequenceMatcher(None, a, b).ratio()
    ta, tb = a.split(), b.split()
    tok = difflib.SequenceMatcher(None, ta, tb).ratio()
    n = min(len(a), len(b), 14)
    pre = difflib.SequenceMatcher(None, a[:n], b[:n]).ratio()
    return 0.45 * ch + 0.35 * tok + 0.20 * pre


def parse_script(path):
    lines = []
    for raw in Path(path).read_text(encoding="utf-8").splitlines():
        m = CODE_RE.match(raw)
        if m and not m.group(2).startswith("["):
            lines.append((m.group(1), m.group(2)))
    if not lines:
        sys.exit(f"error: no '<CODE>  <text>' lines found in {path}")
    return lines


def load_takes(transcripts, take_dirs):
    """[(take_key, entry, path or None)], keyed back to transcript names."""
    keys = set(transcripts)
    out = []
    if not take_dirs:
        return [(k, transcripts[k], None) for k in transcripts]
    for d in take_dirs:
        if not Path(d).is_dir():  # e.g. raw/_rejected before the first apply_takes.py
            continue
        for f in sorted(Path(d).iterdir()):
            if f.suffix.lower() not in MEDIA_EXT or f.name.startswith("."):
                continue
            key = f.name if f.name in keys else None
            if key is None:
                m = PREFIX_RE.match(f.name)
                if m and m.group(1) in keys:
                    key = m.group(1)
            if key is None:
                key = next((k for k in keys if Path(k).stem == f.stem), None)
            if key is None:
                print(f"  ⚠ {f}: not in transcripts — transcribe it first (skipped)", file=sys.stderr)
                continue
            out.append((key, transcripts[key], f))
    return out


def junk_reason(e, min_dur):
    t = norm(e.get("text", ""))
    if not t:
        return "empty"
    for fl in e.get("flags", []):
        if fl in ("phrase", "low-energy", "no-words"):
            return f"hallucination ({fl})"
    if t in HALLUCINATIONS or re.search(r"authorwave|υποτιτλ", t):
        return "hallucination (phrase)"
    if e.get("dur", 99) < min_dur:
        return "too short"
    return None


def lost_word(text, line_norm):
    """' — lost «…»' / ' — «x» heard as «y»' when the transcript shows the
    script's first word missing or mangled, else ''."""
    heard, want = norm(text).split(), (line_norm or "").split()
    # name the lost word only when the transcript shows it: the take opens on
    # the script's 2nd/3rd word (skipped) or on a mangled 1st word — an ad-lib
    # opening («Αυτή είναι η…» for «Η πιο…») says nothing about the cut
    if heard and want and heard[0] != want[0]:
        if heard[0] in want[1:3]:
            return f" — lost «{' '.join(want[:want.index(heard[0], 1)])}»"
        if len(want[0]) >= 3 and difflib.SequenceMatcher(None, heard[0], want[0]).ratio() >= 0.4:
            return f" — «{want[0]}» heard as «{heard[0]}»"
    return ""


def start_check(path, text, line_norm):
    """(reject reason, listen note) for how the take's recording begins."""
    if path is None:
        return None, None
    kind = A.clipped_start(A.file_envelope(path))
    if kind is None:
        return None, None
    # audio alone over-flags: a word can begin on the capture's first frame
    # and still be whole (2026-10-20: 11 takes "at speaking level at 0 s",
    # only 3 really clipped). Reject on the transcript's evidence only.
    lost = lost_word(text, line_norm)
    if lost:
        return f"clipped start (sound at 0 s{', speaking level' if kind == 'clipped' else ''})" + lost, None
    return None, "starts on sound — first word looks intact, listen"


def incomplete_reason(text, line_norm, group_max_len):
    raw = text.strip()
    if raw.endswith(("...", "…")):
        return "trails off (...)"
    if raw.endswith(","):
        return "trails off (,)"
    t = norm(raw)
    for w in RESTART_WORDS:
        if t.endswith(" " + w) and not (line_norm or "").endswith(w):
            return f"restart word at end ({w!r})"
    # an aborted prefix is much shorter than the script line (or, with no
    # script, than the line's longest take — an ad-lib can be longer than the
    # script, so the script length is the fair yardstick when there is one)
    ref = len(line_norm.split()) if line_norm else group_max_len
    if ref and len(t.split()) < 0.7 * ref:
        return "aborted (much shorter than the line)"
    return None


def align(takes, lines, min_score, any_order, skip_pen=0.03):
    """Assign each take (recording order) to a line index or None (junk)."""
    L = len(lines)
    S = [[sim(norm(e["text"]), norm(t)) for _, t in lines] for _, e, _ in takes]
    if any_order:
        return [(max(range(L), key=lambda j: s[j]) if max(s) >= min_score else None) for s in S], S
    NEG = -1e9
    # state = last assigned line (0..L-1) or L for "nothing assigned yet"
    prev = [NEG] * L + [0.0]
    back = []
    for t, (_, e, _) in enumerate(takes):
        cur = [NEG] * (L + 1)
        bp = [None] * (L + 1)
        for st in range(L + 1):  # junk: keep state
            if prev[st] > NEG and prev[st] + min_score > cur[st]:
                cur[st], bp[st] = prev[st] + min_score, (st, None)
        if not e.get("_junk"):
            for j in range(L):
                # best predecessor state p <= j (or start)
                for p in list(range(j + 1)) + [L]:
                    if prev[p] <= NEG:
                        continue
                    gap = (j - p - 1) if p < L else j
                    v = prev[p] - skip_pen * max(0, gap) + S[t][j]
                    if v > cur[j]:
                        cur[j], bp[j] = v, (p, j)
        back.append(bp)
        prev = cur
    st = max(range(L + 1), key=lambda s: prev[s])
    assign = [None] * len(takes)
    for t in range(len(takes) - 1, -1, -1):
        p, j = back[t][st]
        assign[t] = j
        st = p
    return assign, S


def cluster(takes, thr=0.55):
    groups = []  # [(rep_norm, [idx])]
    assign = []
    for i, (_, e, _) in enumerate(takes):
        if e.get("_junk"):
            assign.append(None)
            continue
        t = norm(e["text"])
        best, bj = 0.0, None
        for j in range(max(0, len(groups) - 4), len(groups)):  # recent clusters only
            rep = groups[j][0]
            s = sim(t, rep)
            if rep.startswith(t[: max(6, len(t) - 3)]) or t.startswith(rep[: max(6, len(rep) - 3)]):
                s = max(s, 0.8)  # one is a prefix of the other: an aborted take
            elif len(t.split()) >= 3 and t.split()[:3] == rep.split()[:3]:
                s = max(s, thr)  # same opening words: another attempt at the same line
            if s > best:
                best, bj = s, j
        if bj is not None and best >= thr:
            groups[bj][1].append(i)
            if len(t) > len(groups[bj][0]):
                groups[bj] = (t, groups[bj][1])
            assign.append(bj)
        else:
            groups.append((t, [i]))
            assign.append(len(groups) - 1)
    return assign, groups


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--transcripts", required=True, type=Path)
    p.add_argument("--script", type=Path)
    p.add_argument("--takes", nargs="*", default=[], type=Path)
    p.add_argument("--out", required=True, type=Path, help="keep.tsv to write")
    p.add_argument("--review", type=Path, help="review TSV (default: <out dir>/takes_review.tsv)")
    p.add_argument("--min-score", type=float, default=0.25, help="below this a take is junk")
    p.add_argument("--confident", type=float, default=0.55, help="matches below this are marked '?'")
    p.add_argument("--weak-gap", type=float, default=0.3,
                   help="a take scoring this far below the line's best take can't be the keeper")
    p.add_argument("--min-dur", type=float, default=1.2)
    p.add_argument("--any-order", action="store_true", help="don't assume script order")
    p.add_argument("--allow-clipped", action="store_true",
                   help="takes that start mid-speech stay eligible (marked '!') instead of being rejected")
    a = p.parse_args()

    tr = json.loads(a.transcripts.read_text(encoding="utf-8"))
    takes = load_takes(tr, a.takes)
    if not takes:
        sys.exit("error: no takes found")
    takes.sort(key=lambda x: (x[1].get("created", ""), x[0]))
    reasons = {}
    for k, e, _ in takes:
        r = junk_reason(e, a.min_dur)
        e["_junk"] = bool(r)
        if r:
            reasons[k] = r

    if a.script:
        lines = parse_script(a.script)
        assign, S = align(takes, lines, a.min_score, a.any_order)
        codes = [c for c, _ in lines]
        line_norms = [norm(t) for _, t in lines]
    else:
        assign, groups = cluster(takes)
        codes = [f"T{i + 1:02d}" for i in range(len(groups))]
        line_norms = [None] * len(groups)
        S = None

    groups = {}
    for i, j in enumerate(assign):
        if j is not None:
            groups.setdefault(j, []).append(i)
    status = {}
    keep = {}
    clipped = {}
    notes = {}
    for j, idxs in groups.items():
        maxlen = max(len(norm(takes[i][1]["text"]).split()) for i in idxs)
        chosen = None
        best = max(S[i][j] for i in idxs) if S is not None else None
        for i in reversed(idxs):
            r = incomplete_reason(takes[i][1]["text"], line_norms[j], maxlen)
            c, note = start_check(takes[i][2], takes[i][1]["text"], line_norms[j])
            if note:
                notes[i] = note
            if c:
                clipped[i] = c
                if r is None and not a.allow_clipped:
                    r = c
            if r is None and best is not None and S[i][j] < best - a.weak_gap:
                # a garbled / different line that the alignment parked here
                r = f"weak match ({S[i][j]:.2f} vs best {best:.2f})"
            if r is None and chosen is None:
                chosen = i
            elif r:
                reasons.setdefault(takes[i][0], r)
        if chosen is None and not a.script and len(idxs) == 1:
            for i in idxs:  # a lone fragment in no-script mode: not a line of its own
                assign[i] = None
            continue
        if chosen is None:  # nothing complete: fall back to the latest
            chosen = idxs[-1]
            reasons[takes[chosen][0]] = "no complete take — latest kept, CHECK"
        keep[j] = chosen
        for i in idxs:
            status[i] = "keep" if i == chosen else "reject"
            if i != chosen:
                reasons.setdefault(takes[i][0], f"older take (keeper: {Path(takes[chosen][0]).stem})")

    if not a.script:  # renumber the surviving clusters T01, T02, ... in recording order
        for n, j in enumerate(sorted(keep, key=lambda j: min(groups[j])), 1):
            codes[j] = f"T{n:02d}"

    rows = []
    for i, (k, e, _) in enumerate(takes):
        j = assign[i]
        st = status.get(i, "junk")
        score = S[i][j] if (S is not None and j is not None) else None
        mark = "?" if (score is not None and score < a.confident and st == "keep") else ""
        if st == "keep" and i in clipped:  # --allow-clipped, or no clean take left
            mark += "!"
            reasons[k] = clipped[i] + (f"; {reasons[k]}" if k in reasons else "")
        elif st == "keep" and i in notes:
            mark += "~"
            reasons[k] = notes[i]
        rows.append([e.get("created", ""), Path(k).stem, codes[j] if j is not None else "-", st + mark,
                     "" if score is None else f"{score:.2f}", reasons.get(k, "" if st == "keep" else "no line matched"),
                     e.get("text", "")])

    order = sorted(keep, key=lambda j: j if a.script else min(groups[j]))
    keep_lines = [f"{codes[j]}\t{Path(takes[keep[j]][0]).stem}" for j in order]
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text("\n".join(keep_lines) + "\n", encoding="utf-8")
    review = a.review or a.out.with_name("takes_review.tsv")
    with review.open("w", encoding="utf-8") as f:
        f.write("created\ttake\tcode\tstatus\tscore\treason\ttext\n")
        for r in rows:
            f.write("\t".join(r) + "\n")

    for r in rows:
        print(f"  {r[3]:<7} {r[2]:<5} {r[1]:<14} {r[4]:>4}  {r[6][:70]:<70}  {r[5]}")
    missing = [c for j, c in enumerate(codes) if j not in keep] if a.script else []
    print(f"✓ {len(keep)} kept / {sum(1 for r in rows if r[3].startswith('reject'))} rejected / "
          f"{sum(1 for r in rows if r[3] == 'junk')} junk → {a.out}  (review: {review})")
    hot = [r for r in rows if "!" in r[3]]
    if hot:
        print(f"  ! {len(hot)} keeper(s) start mid-speech (first word clipped) — re-record: " + ", ".join(f"{r[2]}={r[1]}" for r in hot))
    tight = [r for r in rows if "~" in r[3]]
    if tight:
        print(f"  ~ {len(tight)} keeper(s) start on sound (first word looks intact) — listen: " + ", ".join(f"{r[2]}={r[1]}" for r in tight))
    low = [r for r in rows if r[3].startswith("keep?")]
    if low:
        print(f"  ? {len(low)} low-confidence match(es) — check: " + ", ".join(f"{r[2]}={r[1]}" for r in low))
    if missing:
        print(f"  ⚠ no take for: {' '.join(missing)}")


if __name__ == "__main__":
    main()
