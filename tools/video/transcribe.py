#!/usr/bin/env python3
"""
transcribe.py — what was said and when, in one pass.

  tools/video/transcribe.py <dir|files> --out <clip>/transcripts.json     # batch
  tools/video/transcribe.py <media> --subs-out <subs.json>                # one clip, 3-word subtitle chunks

Batch output: {"<file>": {created, dur, onset, lang, model, text, words: [{w, s, e}], flags, aligned}};
incremental (files already in --out are skipped unless --force), rewritten after every file.

  * Cohere Transcribe 2 (_cohere.py) writes the words, the hesitations («εμ») and the word times. Everything after it
    — take selection, cuts, subtitles, checks — reads this one transcript.
  * Fallback, only when Cohere can't run (no Apple GPU, not installed): tinyasr (_tinyasr.py; el en es it pt). Its times
    are ~0.1 s off, so its entries are not `aligned` and check_cuts.py doesn't judge words by them.
  * Brand names it misspells: `fixes.json` of make_takes.py.
  * text on near-silent / very short takes is flagged (flags: phrase / low-energy / too-short) and ignored by
    select_takes.py; --subs-out drops stock phrases («υπότιτλοι …»).
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _venv  # noqa: E402,F401
import _heavy  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import re  # noqa: E402
import subprocess  # noqa: E402
import unicodedata  # noqa: E402
from datetime import datetime, timezone  # noqa: E402

import _audio as A  # noqa: E402
import _text as T  # noqa: E402

MEDIA_EXT = {".mov", ".mp4", ".m4a", ".wav", ".mp3", ".m4v"}
HALLUCINATIONS = [
    "σας ευχαριστω", "σας ευχαριστουμε", "ευχαριστω", "ευχαριστω πολυ", "υποτιτλοι authorwave",
    "υποτιτλισμος authorwave", "thank you", "thanks for watching",
    "thank you for watching", "subtitles by the amaraorg community",
]
PREFIX_RE = re.compile(r"^[A-Za-z]{1,3}\d+[a-z]?_(.+)$")
HALLUCINATION_RE = re.compile(r"authorwave|υποτιτλ|amara\.org|subtitles by", re.I)


def drop_hallucinations(words):
    """Words without whisper's stock inventions: any word matching HALLUCINATION_RE (accent-free) and a
    trailing 1–3 word phrase that is one of HALLUCINATIONS («σας ευχαριστούμε» over quiet)."""
    words = [w for w in words if not HALLUCINATION_RE.search(norm(w["word"]))]
    for n in (3, 2, 1):
        if len(words) >= n and norm(" ".join(w["word"] for w in words[-n:])) in HALLUCINATIONS:
            return words[:-n]
    return words


def norm(s):
    s = unicodedata.normalize("NFD", s.lower())
    s = "".join(c for c in s if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", s)).strip()


def creation_time(path):
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries",
             "format_tags=com.apple.quicktime.creationdate,creation_time", "-of", "json", str(path)],
            capture_output=True, text=True, check=True).stdout
        tags = json.loads(out).get("format", {}).get("tags", {})
        t = tags.get("com.apple.quicktime.creationdate") or tags.get("creation_time")
        if t:
            return t
    except (subprocess.CalledProcessError, json.JSONDecodeError):
        pass
    st = os.stat(path)
    ts = getattr(st, "st_birthtime", st.st_mtime)
    return datetime.fromtimestamp(ts, timezone.utc).isoformat()


def collect(paths):
    files = []
    for p in paths:
        p = Path(p)
        if p.is_dir():
            files += sorted(f for f in p.iterdir() if f.suffix.lower() in MEDIA_EXT and not f.name.startswith("."))
        elif p.exists():
            files.append(p)
        else:
            sys.exit(f"error: {p} not found")
    return files


def flags_for(text, words, dur, db, lv, min_dur):
    flags = []
    n = norm(text)
    if n in HALLUCINATIONS or HALLUCINATION_RE.search(text):
        flags.append("phrase")
    if lv.peak < -45 or lv.peak - lv.floor < 15:
        flags.append("low-energy")
    if dur < min_dur:
        flags.append("too-short")
    if not words and not text.strip():
        flags.append("no-words")
    return flags


def listen(audio, lang="el"):
    """([{word, start, end}], model name) of a 16 kHz array; ([], "") when there is no speech in it."""
    if not A.speech_spans(audio):
        return [], ""
    try:
        import _cohere
        return _cohere.listen(audio, lang), "cohere"
    except (ImportError, RuntimeError, OSError) as e:
        import _tinyasr
        if not _tinyasr.supports(lang):
            raise
        print(f"  ⚠ Cohere can't run ({e}) — using tinyasr", file=sys.stderr)
        return _tinyasr.listen(audio, lang), "tinyasr"


def chunk(words, size):
    out = []
    for i in range(0, len(words), size):
        c = words[i:i + size]
        out.append({"start": c[0]["start"], "end": c[-1]["end"],
                    "text": " ".join(w["word"] for w in c), "words": c})
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("inputs", nargs="+", help="media files and/or folders of takes")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--subs-out", type=Path, help="write chunked subtitle JSON (single input)")
    g.add_argument("--out", type=Path, help="write/update batch transcripts JSON")
    p.add_argument("--lang", default="el", help="language code, or 'auto'")
    p.add_argument("--force", action="store_true", help="re-transcribe files already in --out")
    a = p.parse_args()
    _heavy.heavy()  # one heavy job at a time on this machine
    files = collect(a.inputs)
    if not files:
        sys.exit("error: no media files found")
    if a.subs_out and len(files) != 1:
        sys.exit("error: --subs-out takes exactly one media file")

    existing = {}
    if a.out and a.out.exists():
        existing = json.loads(a.out.read_text(encoding="utf-8"))

    # a take renamed "<CODE>_<name>" by apply_takes.py is still "<name>" in the JSON
    def key(f):
        if f.name in existing:
            return f.name
        m = PREFIX_RE.match(f.name)
        return m.group(1) if m and m.group(1) in existing else None

    # "pass": "fast" = a text-only entry of the old two-pass tool: no word times, do it again
    todo = files if (a.subs_out or a.force) else [f for f in files if key(f) is None or existing[key(f)].get("pass") == "fast"]
    if not todo:
        print(f"✓ all {len(files)} file(s) already in {a.out} (use --force to redo)")
        return

    for n, f in enumerate(todo, 1):
        print(f"[{n}/{len(todo)}] {f.name}", file=sys.stderr)
        audio = A.load_audio(f)
        db = A.envelope_db(audio)
        lv = A.Levels(db)
        onset, dur = A.speech_onset(db, lv), len(audio) / A.SR
        words, model = listen(audio, a.lang)
        text = " ".join(w["word"] for w in words)
        flags = flags_for(text, words, dur, db, lv, 1.2)
        if a.subs_out:
            subs = chunk([w for w in drop_hallucinations(words) if not T.is_filler(w["word"])], 3)  # hesitations: never subtitled
            a.subs_out.parent.mkdir(parents=True, exist_ok=True)
            a.subs_out.write_text(json.dumps(subs, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"✓ {len(subs)} chunks → {a.subs_out}" + (f"  (flags: {', '.join(flags)})" if flags else ""))
            for s in subs:
                print(f"  [{s['start']:.2f}–{s['end']:.2f}] {s['text']}")
            return
        existing[key(f) or f.name] = {
            "created": creation_time(f),
            "dur": round(dur, 3),
            "onset": None if onset is None else round(onset, 2),
            "lang": a.lang,
            "model": model,
            "text": text,
            "words": [{"w": w["word"], "s": w["start"], "e": w["end"]} for w in words],
            "aligned": model == "cohere",
            "flags": flags,
        }
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(json.dumps(existing, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"    {text}" + (f"   [flags: {', '.join(flags)}]" if flags else ""), file=sys.stderr)
    print(f"✓ {len(todo)} transcribed → {a.out} ({len(existing)} total)")


if __name__ == "__main__":
    main()
