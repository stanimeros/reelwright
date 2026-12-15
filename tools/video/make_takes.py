#!/usr/bin/env python3
"""
make_takes.py — build a composition's take list + per-take subtitles from the
kept takes: writes takes.js, subs/<CODE>.json and subs/index.js.

  tools/video/make_takes.py --transcripts <transcripts.json> --keep <keep.tsv> \
      --media <public/<client>/clips/<CLIP>/media> --out <src/.../reel/<CLIP>> \
      [--fixes fixes.json] [--retime] [--force-subs]

keep.tsv rows: "<CODE>\t<take stem>[\t<start>-<end>]". The optional range (source
seconds, e.g. from the transcript's word times; a word is in it by its middle) takes one line out of a longer
recording — a continuous voice-over read top to bottom, several lines per
file: only words inside the range are used and onset / decay are measured
inside it (the decay never runs into the next word).

Per take (code from keep.tsv, media file "<CODE>_<stem>.mov" in --media):
  from = voice onset measured from the audio (soft σ/φ/θ onsets included) - --lead
  to   = where the last word's sound has fully decayed (not whisper's word end,
         which lands 0.1-0.2 s early) + --pad, clear of any following sound
  subs = whisper words in --chunk-word chunks, first word snapped to the onset,
         spelling fixes applied, "?" → ";" for Greek (--lang el)

  cuts = jump cuts over the pauses inside the take (--cut-pauses): every pause
         between words >= --cut-pauses s (measured from the audio, like
         find_pauses.py) is cut, keeping --cut-pad s of it on both sides, so
         two lines read in one take play as one breath, not a 1 s gap.
         The timeline (src/kit buildTimeline) plays the parts back to back.

A range whose first or last word touches its neighbour (no pause, e.g. «…ύψος. Δηλαδή…») starts/ends in
the dip between the two words (_audio.word_dip) — marked `midStart: true` / `midEnd: true`, which
check_cuts.py then reports but never moves (listen to them).

takes.js entry:  CODE: { src: "<CODE>_<stem>", from: X, to: Y, subs: "CODE"[, cuts: [[a, b], ...]] }, // text
Re-running keeps what you hand-tuned: existing entries keep from/to and extra
props (pos, zoom, speed, volume, cuts, ...) unless --retime (a kept entry
without `cuts:` gets them added; write `cuts: []` to keep every pause); existing subs/<CODE>.json
are left alone unless --force-subs. Always verify afterwards with
  tools/video/check_cuts.py <out>/takes.js

Subtitles come from each take's OWN audio: whisper on the played range alone + forced alignment
(transcribe.transcribe_slice; cached in <clip>/slices.json) — a long transcript drops repeated words and
misplaces words by up to a second. --no-slice-subs = the long transcript's words.

--flaws flaws.json (find_flaws.py): every fix="cut" range of a take is applied — at the take's start it moves
`from`, at its end `to`, otherwise it joins `cuts` — and the subtitles of those takes are rewritten without
the removed words. Hesitations («εεε», «ε,») are never subtitled and never open/close a take.

--fixes JSON: {"wrong": "right", ...} applied to every take, or
{"*": {...}, "<CODE>": {...}} for per-take fixes. Keys match whole words
(case-insensitive, punctuation kept from the original); a key or value with
spaces merges/splits words ("stanimeros .com": "stanimeros.com",
"χάνεσαι": "χάνεις σε"), timing is split/merged accordingly.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _venv  # noqa: E402,F401
import json  # noqa: E402
import re  # noqa: E402
import subprocess  # noqa: E402

import _audio as A  # noqa: E402
import _text as T  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
# timing defaults (user, 2026-12-15: "give some breath from cut to cut"; vlog 20261215)
LEAD, PAD = 0.15, 0.22          # s kept before the voice onset / after it has decayed
CUT_PAUSES, CUT_PAD = 0.6, 0.2  # pauses ≥ 0.6 s inside a take are cut, keeping 0.2 s of them on each side;
                                # a cut that would remove < 0.45 s is skipped (a visible jump for nothing)
CHUNK = 3                       # max words per subtitle chunk
ENTRY_RE = re.compile(r'^\s*"?(?P<code>[\w-]+)"?:\s*\{\s*src:\s*"(?P<src>[^"]+)",\s*from:\s*(?P<from>[\d.]+),\s*to:\s*(?P<to>[\d.]+)(?P<rest>[^}]*)\}', re.M)
PUNCT_RE = re.compile(r"^(.*?)([.,;:!?…]*)$", re.S)
IDENT_RE = re.compile(r"^[A-Za-z_$][\w$]*$")


def strip_p(w):
    return PUNCT_RE.match(w).group(1).lower()


def apply_fixes(words, fixes):
    """words: [{word,start,end}] → fixed copy."""
    if not fixes:
        return words
    rules = sorted(((k.split(), v.split()) for k, v in fixes.items()), key=lambda r: -len(r[0]))
    out, i = [], 0
    while i < len(words):
        for src, dst in rules:
            n = len(src)
            seg = words[i:i + n]
            if len(seg) == n and [strip_p(w["word"]) for w in seg] == [s.lower() for s in src]:
                punct = PUNCT_RE.match(seg[-1]["word"]).group(2)
                s, e = seg[0]["start"], seg[-1]["end"]
                total = sum(len(d) for d in dst) or 1
                t = s
                for k, d in enumerate(dst):
                    t2 = e if k == len(dst) - 1 else t + (e - s) * len(d) / total
                    out.append({"word": d + (punct if k == len(dst) - 1 else ""), "start": round(t, 3), "end": round(t2, 3)})
                    t = t2
                i += n
                break
        else:
            out.append(dict(words[i]))
            i += 1
    return out


def snap_range(db, lv, a, b):
    """A take's edges from its keep.tsv range, snapped to the SOUND (the range is the editorial decision; words
    don't decide edges — whisper's and even aligned times are unreliable exactly around stumbles):
      start in quiet → the next voice onset − LEAD (never before the previous voice has decayed)
      start in voice → the nearest dip between two words (±0.15 s, _audio.word_dip) → midStart
      end in quiet   → where the last voice before it decays + PAD (never into the next voice)
      end in voice   → the nearest dip → midEnd
    → (from, to, mid_start, mid_end)."""
    def voiced(t):
        i = int(round(t / A.HOP))
        return 0 <= i < len(db) and db[max(0, i - 2): i + 3].max() >= lv.voice
    if voiced(a):
        dip = A.word_dip(db, a)
        frm, ms = (dip, True) if dip is not None else (a, True)
    else:
        on = A.speech_onset(db, lv, t_from=a, t_to=b)
        frm, ms = (A.cut_before(db, lv, on, LEAD) if on is not None else a), False
    if voiced(b):
        dip = A.word_dip(db, b)
        to, me = (dip, True) if dip is not None else (b, True)
    else:
        tail = A.speech_end_after(db, b, lv)
        to, me = A.cut_after(db, lv, tail, PAD), False
    return round(frm, 2), round(to, 2), ms, me


def strip_fillers(words):
    """Drop hesitations («εεε», «ε,») at the start/end of a take: from/to are timed on real words."""
    i, j = 0, len(words)
    while i < j and T.is_filler(words[i]["word"]):
        i += 1
    while j > i and T.is_filler(words[j - 1]["word"]):
        j -= 1
    return words[i:j]


CUTS_RE = re.compile(r"cuts:\s*\[((?:\s*\[[^\]]*\]\s*,?)*)\s*\]")
TRIMS_RE = re.compile(r"trims:\s*\[((?:\s*\[[^\]]*\]\s*,?)*)\s*\]")


def parse_cuts(extras, trims=False):
    out = []
    for rx in (CUTS_RE, TRIMS_RE) if trims else (CUTS_RE,):
        m = rx.search(extras or "")
        out += [[float(x), float(y)] for x, y in re.findall(r"\[\s*([\d.]+)\s*,\s*([\d.]+)\s*\]", m.group(1))] if m else []
    return sorted(out)


def apply_flaw_cuts(frm, to, extras, flaw_cuts):
    """find_flaws.py fix=cut ranges → a cut at the take's start moves `from`, at its end moves `to`, else it
    joins `cuts` (overlapping cuts merge). Idempotent: a range already removed is skipped."""
    cuts, n = parse_cuts(extras), 0
    for a, b in sorted(flaw_cuts):
        if b <= frm or a >= to or any(c0 <= a and b <= c1 for c0, c1 in cuts) or (a <= frm and b <= frm):
            continue
        if a <= frm + 0.05:
            frm, n = b, n + 1
        elif b >= to - 0.05:
            to, n = a, n + 1
        else:
            cuts.append([a, b])
            n += 1
    merged = []
    for c in sorted(c for c in cuts if frm < c[0] < c[1] < to):
        if merged and c[0] <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], c[1])
        else:
            merged.append(c)
    js = "cuts: [" + ", ".join(f"[{x:g}, {y:g}]" for x, y in merged) + "]"
    extras = CUTS_RE.sub(js, extras) if CUTS_RE.search(extras or "") else (f"{js}, {extras}" if extras else js)
    return round(frm, 2), round(to, 2), extras, n


def sub_words(words, frm, to, extras):
    """Subtitle words: no hesitations, nothing that the take's from/to/cuts remove (by the word's middle)."""
    cuts = parse_cuts(extras, trims=True)
    def kept(w):
        # from/to: a word stays while any real part of it plays — whisper stretches a word over the noise
        # before it («είναι» over a throat-clear), so its middle can sit before a trimmed `from`
        if w["end"] <= frm + 0.1 or w["start"] >= to - 0.1:
            return False
        mid = (w["start"] + w["end"]) / 2
        return not any(a <= mid <= b for a, b in cuts)
    return [w for w in words if not T.is_filler(w["word"]) and kept(w)]


def chunk(words, size, cuts=()):
    """Subtitle chunks of ≤ size words that read as phrases: a chunk ends at a sentence end (. ; ! ?), at a
    comma once it has 2 words, before a pause ≥ 0.35 s and never runs across a cut. A word after a sentence end
    starts with a capital (cuts can join «…StampFly. είναι»). Highlights start 0.05 s early (aligned word
    starts run ~0.08 s late), never before the previous word ends."""
    out, cur = [], []
    for i, w in enumerate(words):
        w = dict(w)
        first = i == 0 or words[i - 1]["word"][-1:] in ".;!?"
        greek = bool(re.match(r"[\u0370-\u03FF\u1F00-\u1FFF]", w["word"]))
        if first and w["word"][:1].islower():
            w["word"] = w["word"][:1].upper() + w["word"][1:]
        elif not first and greek and w["word"][:1].isupper() and not w["word"].isupper():
            w["word"] = w["word"][:1].lower() + w["word"][1:]  # whisper capitalises after its own segment breaks
        w["start"] = round(max(w["start"] - 0.05, words[i - 1]["end"] if i else 0.0), 3)
        cur.append(w)
        nxt = words[i + 1] if i + 1 < len(words) else None
        brk = (len(cur) >= size or w["word"][-1:] in ".;!?" or (w["word"][-1:] == "," and len(cur) >= 2) or nxt is None
               or nxt["start"] - w["end"] >= 0.35 or any(w["end"] <= a < nxt["start"] + 0.01 for a, _ in cuts))
        if brk:
            out.append({"start": cur[0]["start"], "end": cur[-1]["end"], "text": " ".join(x["word"] for x in cur), "words": cur})
            cur = []
    return out


def media_fps(path):
    """Whole-number frame rate of a media file's video stream (None for audio-only)."""
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=avg_frame_rate",
                          "-of", "csv=p=0", str(path)], capture_output=True, text=True).stdout.strip()
    num, _, den = out.partition("/")
    try:
        return round(float(num) / float(den or 1)) or None
    except (ValueError, ZeroDivisionError):
        return None


def find_media(media, code, stem):
    for name in (f"{code}_{stem}", stem):
        for ext in (".mov", ".MOV", ".mp4", ".m4a"):
            p = media / f"{name}{ext}"
            if p.exists():
                return p
    return None


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--transcripts", required=True, type=Path)
    p.add_argument("--keep", required=True, type=Path)
    p.add_argument("--media", required=True, type=Path, help="prepped media dir (prep_media.py --keep-names)")
    p.add_argument("--out", required=True, type=Path, help="composition dir to write takes.js + subs/ into")
    p.add_argument("--media-const", help='MEDIA path relative to public/ (default: from --media)')
    p.add_argument("--fixes", type=Path)
    p.add_argument("--lang", default="el")
    p.add_argument("--retime", action="store_true", help="recompute from/to of existing entries too")
    p.add_argument("--force-subs", action="store_true", help="overwrite existing subs/<CODE>.json")
    p.add_argument("--flaws", type=Path, help="flaws.json from find_flaws.py: apply its fix=cut entries")
    p.add_argument("--hotwords", help="brand names for the per-take subtitle transcription (as transcribe.py)")
    a = p.parse_args()

    tr = json.loads(a.transcripts.read_text(encoding="utf-8"))
    by_stem = {}
    for k, v in tr.items():
        st = Path(k).stem
        by_stem[st] = v
        m = re.match(r"^[A-Za-z]{1,3}\d+[a-z]?_(.+)$", st)
        if m:
            by_stem.setdefault(m.group(1), v)
    keep = []
    for ln in a.keep.read_text(encoding="utf-8").splitlines():
        if ln.strip() and not ln.startswith("#"):
            parts = [x.strip() for x in ln.split("\t")]
            rng = None
            if len(parts) > 2 and parts[2]:
                m = re.match(r"^([\d.]+)\s*-\s*([\d.]+)$", parts[2])
                if not m:
                    sys.exit(f"error: bad range {parts[2]!r} in {a.keep} (want <start>-<end> seconds)")
                rng = (float(m.group(1)), float(m.group(2)))
            keep.append((parts[0], parts[1], rng))
    fixes_all = json.loads(a.fixes.read_text(encoding="utf-8")) if a.fixes else {}
    flaws = json.loads(a.flaws.read_text(encoding="utf-8")) if a.flaws else []
    slices_path = a.transcripts.with_name("slices.json")  # cache of per-take subtitle transcriptions
    slices = json.loads(slices_path.read_text(encoding="utf-8")) if slices_path.exists() else {}
    audio_cache, sub_jobs = {}, []
    per_take = isinstance(fixes_all.get("*"), dict) or any(isinstance(v, dict) for v in fixes_all.values())
    media_rel = a.media_const or str(a.media.resolve().relative_to(ROOT / "public"))

    takes_js = a.out / "takes.js"
    old = {}
    if takes_js.exists():
        for m in ENTRY_RE.finditer(takes_js.read_text(encoding="utf-8")):
            old[m.group("code")] = m
    subs_dir = a.out / "subs"
    subs_dir.mkdir(parents=True, exist_ok=True)

    lines, errors, rates = [], 0, set()
    for code, stem, rng in keep:
        e = by_stem.get(stem)
        media = find_media(a.media, code, stem)
        if media is not None and media_fps(media):
            rates.add(media_fps(media))
        if e is None or media is None:
            print(f"  ✗ {code}: {'no transcript' if e is None else 'no media file'} for {stem}", file=sys.stderr)
            errors += 1
            continue
        if e.get("pass") == "fast":
            print(f"  ✗ {code}: {stem} only has the --fast (text-only) transcript — run the deep "
                  f"pass on the keepers first: transcribe.py <raw dir> --out <transcripts.json>", file=sys.stderr)
            errors += 1
            continue
        db = A.file_envelope(media)
        lv = A.Levels(db)
        all_words = [{"word": w["w"], "start": w["s"], "end": w["e"]} for w in e["words"]]
        if rng:
            # a word belongs to the range by its MIDDLE: aligned times shift ±0.1 s against the times the range
            # was picked from (20261215 P1 lost «Ουσιαστικά» aligned at 7.13 for a range starting at 7.2)
            words = strip_fillers([w for w in all_words if rng[0] <= (w["start"] + w["end"]) / 2 <= rng[1]])
            if not words:
                print(f"  ✗ {code}: no words of {stem} inside {rng[0]}-{rng[1]}", file=sys.stderr)
                errors += 1
                continue
            onset = None
        else:
            words = strip_fillers(all_words)
            lead_in = [w["end"] for w in all_words if words and w["end"] <= words[0]["start"]]  # stripped «εεε»
            onset = (A.speech_onset(db, lv, t_from=max(lead_in[-1], words[0]["start"] - 0.4), t_to=words[0]["end"])
                     if lead_in else A.speech_onset(db, lv))
        if words and onset is not None and words[0]["start"] < onset - 0.05:
            words[0]["start"] = round(min(onset, words[0]["end"] - 0.05), 2)
        fx = (dict(fixes_all.get("*", {}), **fixes_all.get(code, {})) if per_take else fixes_all)
        words = apply_fixes(words, fx)
        if a.lang == "el":
            for w in words:
                w["word"] = w["word"].replace("?", ";")
        text = " ".join(w["word"] for w in words)

        if code in old and not a.retime:
            m = old[code]
            frm, to, rest = float(m.group("from")), float(m.group("to")), m.group("rest")
            how = "kept"
        else:
            rest = old[code].group("rest") if code in old else ', subs: "' + code + '" '
            how = "timed"
            if rng:
                frm, to, ms, me = snap_range(db, lv, *rng)
                for flag, on in (("midStart", ms), ("midEnd", me)):
                    rest = re.sub(rf",?\s*{flag}:\s*true", "", rest)
                    if on:
                        rest = rest.rstrip() + f", {flag}: true "
            else:  # a whole take: its first word's onset to its last word's decay
                start = onset if onset is not None else (words[0]["start"] if words else 0.0)
                frm = A.cut_before(db, lv, start, LEAD)
                to = A.cut_after(db, lv, A.utterance_end(db, words[-1]["end"] if words else start, lv), PAD)
        extras = re.sub(r'\s*,?\s*subs:\s*"[^"]*"', "", rest).strip().strip(",").strip()
        if how == "timed":
            # re-timed: a kept cut outside the new from/to would make a negative-length part
            def _inside(m):
                pairs = re.findall(r"\[\s*([\d.]+)\s*,\s*([\d.]+)\s*\]", m.group(1))
                ok = [p for p in pairs if frm < float(p[0]) < float(p[1]) < to]
                return "cuts: [" + ", ".join(f"[{p[0]}, {p[1]}]" for p in ok) + "]" if ok else ""
            extras = re.sub(r"cuts:\s*\[((?:\s*\[[^\]]*\]\s*,?)*)\s*\]", _inside, extras)
            extras = re.sub(r"^\s*,\s*|\s*,\s*$", "", re.sub(r",\s*,", ",", extras)).strip()
        if not re.search(r"\bcuts:", extras):
            cuts = A.pause_cuts(db, lv, CUT_PAUSES, CUT_PAD, 0.45, t_from=frm, t_to=to)
            if cuts:
                cut_js = "cuts: [" + ", ".join(f"[{c['start']:g}, {c['end']:g}]" for c in cuts) + "]"
                extras = f"{cut_js}, {extras}" if extras else cut_js
                how += f", {len(cuts)} pause cut(s) −{sum(c['dur'] for c in cuts):.2f}s"
        mine = [f for f in flaws if f.get("code") == code and f.get("fix") == "cut" and f.get("cut")]
        flaw_cuts = [f["cut"] for f in mine if not f.get("inside")]
        n_applied = 0
        if flaw_cuts:
            frm, to, extras, n_applied = apply_flaw_cuts(frm, to, extras, flaw_cuts)
            if any(f.get("start_in_word") for f in mine) and "midStart" not in extras:
                extras += ", midStart: true"
        trims = sorted(f["cut"] for f in mine if f.get("inside") and frm < f["cut"][0] < f["cut"][1] < to)
        if trims:
            js = "trims: [" + ", ".join(f"[{x:g}, {y:g}]" for x, y in trims) + "]"
            extras = TRIMS_RE.sub(js, extras) if TRIMS_RE.search(extras) else (f"{extras}, {js}" if extras else js)
            n_applied += len(trims)
        flaw_cuts = flaw_cuts or trims
        if n_applied:
            how += f", {n_applied} flaw cut(s)"
        key = code if IDENT_RE.match(code) else json.dumps(code)
        src = media.stem
        obj = f'{{ src: "{src}", from: {frm:g}, to: {to:g}, subs: "{code}"' + (f", {extras}" if extras else "") + " }"
        lines.append(f"  {key}: {obj}, // {text}")

        sp = subs_dir / f"{code}.json"
        if a.force_subs or not sp.exists() or (flaw_cuts and n_applied):
            # written after the loop: all takes' subtitle slices are transcribed in ONE whisper run
            sub_jobs.append({"sp": sp, "media": media, "frm": frm, "to": to, "extras": extras, "words": words, "fx": fx})
            sub_how = "subs written"
        else:
            sub_how = "subs kept"
        print(f"  ✓ {code:<5} {src:<16} from={frm:<5g} to={to:<5g} ({how}, {sub_how})  {text}")

    # subtitles from each take's OWN audio (whisper on the played range + forced alignment): the long-file
    # transcript drops/misplaces words. Missing slices are transcribed together — one whisper run over all of
    # them glued with silence (transcribe.transcribe_slices): ~5–10 s of fixed cost per call made 10 takes 1.5 min
    if sub_jobs:
        todo = [j for j in sub_jobs if f"{j['media'].name}@{j['frm']:.2f}-{j['to']:.2f}" not in slices]
        if todo:
            import transcribe as TR
            for j in todo:
                if j["media"] not in audio_cache:  # one decode per source file, not one per take
                    audio_cache[j["media"]] = A.load_audio(j["media"])
            got = TR.transcribe_slices([(audio_cache[j["media"]], j["frm"], j["to"]) for j in todo], a.lang, a.hotwords)
            for j, ws in zip(todo, got):
                slices[f"{j['media'].name}@{j['frm']:.2f}-{j['to']:.2f}"] = ws
            slices_path.write_text(json.dumps(slices, ensure_ascii=False, indent=1), encoding="utf-8")
    for j in sub_jobs:
        sw = [{"word": w["w"], "start": w["s"], "end": w["e"]} for w in slices[f"{j['media'].name}@{j['frm']:.2f}-{j['to']:.2f}"]]
        sw = apply_fixes(sw, j["fx"])
        if a.lang == "el":
            for w in sw:
                w["word"] = w["word"].replace("?", ";")
        j["sp"].write_text(json.dumps(chunk(sub_words(sw, j["frm"], j["to"], j["extras"]), CHUNK,
                                            parse_cuts(j["extras"], trims=True)), ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    codes = [c for c, _, _ in keep]
    if len(rates) > 1:
        print(f"  ! media at different frame rates {sorted(rates)} — re-prep with one prep_media.py --fps", file=sys.stderr)
    fps = max(rates) if rates else 30
    header = f"""// Kept takes (one per script line, picked by tools/video/select_takes.py → keep.tsv).
// `from`/`to` trim each take (source seconds). Generated by tools/video/make_takes.py;
// after editing by hand verify with
//   tools/video/check_cuts.py {takes_js.resolve().relative_to(ROOT) if takes_js.resolve().is_relative_to(ROOT) else takes_js} --fix
// Optional per take: pos (object-position of the crop), zoom, speed, volume.
const MEDIA = "{media_rel}";
export {{ MEDIA }};
// Frame rate of the prepped media (prep_media.py keeps the original's): pass it to the composition.
export const FPS = {fps};

export const TAKES = {{
"""
    takes_js.write_text(header + "\n".join(lines) + "\n};\n", encoding="utf-8")
    ids = [c for c in codes if IDENT_RE.match(c)]
    idx = "".join(f'import {c} from "./{c}.json";\n' for c in ids)
    idx += "\nexport const SUBS = { " + ", ".join(ids) + " };\n"
    (subs_dir / "index.js").write_text(idx, encoding="utf-8")
    print(f"✓ {len(lines)} take(s) → {takes_js}, {subs_dir}/")
    if errors:
        sys.exit(1)


if __name__ == "__main__":
    main()
