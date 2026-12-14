#!/usr/bin/env python3
"""
make_takes.py — build a composition's take list + per-take subtitles from the
kept takes: writes takes.js, subs/<CODE>.json and subs/index.js.

  tools/video/make_takes.py --transcripts <transcripts.json> --keep <keep.tsv> \
      --media <public/<client>/clips/<CLIP>/media> --out <src/.../reel/<CLIP>> \
      [--fixes fixes.json] [--retime] [--force-subs]

keep.tsv rows: "<CODE>\t<take stem>[\t<start>-<end>]". The optional range (source
seconds, e.g. from the transcript's word times) takes one line out of a longer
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

takes.js entry:  CODE: { src: "<CODE>_<stem>", from: X, to: Y, subs: "CODE"[, cuts: [[a, b], ...]] }, // text
Re-running keeps what you hand-tuned: existing entries keep from/to and extra
props (pos, zoom, speed, volume, cuts, ...) unless --retime (a kept entry
without `cuts:` gets them added; write `cuts: []` to keep every pause); existing subs/<CODE>.json
are left alone unless --force-subs. Always verify afterwards with
  tools/video/check_cuts.py <out>/takes.js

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

ROOT = Path(__file__).resolve().parents[2]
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


def chunk(words, size):
    return [{"start": c[0]["start"], "end": c[-1]["end"], "text": " ".join(w["word"] for w in c), "words": c}
            for c in (words[i:i + size] for i in range(0, len(words), size))]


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
    p.add_argument("--chunk", type=int, default=3)
    p.add_argument("--lead", type=float, default=0.10, help="seconds kept before the voice onset")
    p.add_argument("--pad", type=float, default=0.08, help="seconds kept after the voice decays")
    p.add_argument("--cut-pauses", type=float, default=0.5, help="jump-cut pauses inside a take longer than this (s); 0 = off")
    p.add_argument("--cut-pad", type=float, default=0.1, help="pause kept on each side of a pause cut (s)")
    p.add_argument("--retime", action="store_true", help="recompute from/to of existing entries too")
    p.add_argument("--force-subs", action="store_true", help="overwrite existing subs/<CODE>.json")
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
            words = [w for w in all_words if rng[0] - 0.05 <= w["start"] <= rng[1]]
            if not words:
                print(f"  ✗ {code}: no words of {stem} inside {rng[0]}-{rng[1]}", file=sys.stderr)
                errors += 1
                continue
            after = [w["start"] for w in all_words if w["start"] > words[-1]["start"]]
            next_word = after[0] if after else None
            before = [w["end"] for w in all_words if w["end"] <= words[0]["start"]]
            onset = A.speech_onset(db, lv, t_from=max(before[-1] if before else 0.0, words[0]["start"] - 0.4),
                                   t_to=words[0]["end"])
        else:
            words, next_word = all_words, None
            onset = A.speech_onset(db, lv)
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
            start = onset if onset is not None else (words[0]["start"] if words else 0.0)
            frm = A.cut_before(db, lv, start, a.lead)
            last_end = words[-1]["end"] if words else start
            tail = A.utterance_end(db, last_end, lv)
            if next_word is not None:
                tail = min(tail, next_word - 0.04)
            to = A.cut_after(db, lv, max(tail, last_end), a.pad)
            if next_word is not None:
                to = min(to, round(next_word - 0.02, 2))
            rest = old[code].group("rest") if code in old else ', subs: "' + code + '" '
            how = "timed"
        extras = re.sub(r'\s*,?\s*subs:\s*"[^"]*"', "", rest).strip().strip(",").strip()
        if how == "timed":
            # re-timed: a kept cut outside the new from/to would make a negative-length part
            def _inside(m):
                pairs = re.findall(r"\[\s*([\d.]+)\s*,\s*([\d.]+)\s*\]", m.group(1))
                ok = [p for p in pairs if frm < float(p[0]) < float(p[1]) < to]
                return "cuts: [" + ", ".join(f"[{p[0]}, {p[1]}]" for p in ok) + "]" if ok else ""
            extras = re.sub(r"cuts:\s*\[((?:\s*\[[^\]]*\]\s*,?)*)\s*\]", _inside, extras)
            extras = re.sub(r"^\s*,\s*|\s*,\s*$", "", re.sub(r",\s*,", ",", extras)).strip()
        if a.cut_pauses > 0 and not re.search(r"\bcuts:", extras):
            cuts = A.pause_cuts(db, lv, a.cut_pauses, a.cut_pad, 0.15, t_from=frm, t_to=to)
            if cuts:
                cut_js = "cuts: [" + ", ".join(f"[{c['start']:g}, {c['end']:g}]" for c in cuts) + "]"
                extras = f"{cut_js}, {extras}" if extras else cut_js
                how += f", {len(cuts)} pause cut(s) −{sum(c['dur'] for c in cuts):.2f}s"
        key = code if IDENT_RE.match(code) else json.dumps(code)
        src = media.stem
        obj = f'{{ src: "{src}", from: {frm:g}, to: {to:g}, subs: "{code}"' + (f", {extras}" if extras else "") + " }"
        lines.append(f"  {key}: {obj}, // {text}")

        sp = subs_dir / f"{code}.json"
        if a.force_subs or not sp.exists():
            sp.write_text(json.dumps(chunk(words, a.chunk), ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
            sub_how = "subs written"
        else:
            sub_how = "subs kept"
        print(f"  ✓ {code:<5} {src:<16} from={frm:<5g} to={to:<5g} ({how}, {sub_how})  {text}")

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
