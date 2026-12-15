#!/usr/bin/env python3
"""
transcribe.py — local faster-whisper transcription with word timestamps.

Two output modes:

  Subtitles for one clip (classic talking-clip flow):
    tools/video/transcribe.py <media> --subs-out <clip_subs_raw.json>
      → [{start, end, text, words: [{word, start, end}]}, ...] in 3-word chunks

  Batch transcripts for a folder of takes (select_takes.py / make_takes.py):
    tools/video/transcribe.py <dir|file> [...] --out <transcripts.json>
      → {"<file name>": {created, dur, onset, text, words: [{w, s, e}], flags}}
      Incremental: files already in the JSON are skipped (unless --force) and
      the JSON is rewritten after every take, so a long run can be resumed.

  Two passes for a big batch of takes (76 takes ≈ 1.5 min fast vs ≈ 9 min deep):
    --fast   identification only: whisper `small`, greedy, text without word
             timestamps (~4x realtime on an M4). Misspells names/rare words but
             is plenty for select_takes.py's fuzzy match. Entries get
             "pass": "fast" and no words.
    (deep)   default: large-v3 + word timestamps, for subtitles. Run it on the
             keepers only (after apply_takes.py, on $C/raw without _rejected):
             fast entries are upgraded in place, so make_takes.py gets words.
    --hotwords "stanimeros.com"  bias both passes toward brand / Latin names the
             model otherwise spells in Greek ("στανήμερο στον τίλιο"); keep it
             to the few names in the script — a long list hurts other words.

Fixes over the old transcribe_whisper.py:
  * audio is decoded with ffmpeg to 16 kHz mono float32 and passed to whisper
    as an array (faster-whisper's own PyAV decode crashes on some PyAV
    versions: "open() got an unexpected keyword argument 'metadata_errors'")
  * the measured voice onset is stored and the first word's start is snapped
    to it (whisper often reports 0.0 for a voice that starts 0.4-1.0 s in)
  * hallucinations on near-silent / very short takes are flagged
    ("Σας ευχαριστώ.", "Υπότιτλοι AUTHORWAVE", ...): flags = phrase /
    low-energy / too-short. Flagged takes keep their entry (so the run is
    resumable) but select_takes.py ignores them; in --subs-out mode
    hallucinated chunks are dropped unless --keep-hallucinations.

Silence is skipped (both passes): faster-whisper's Silero VAD drops every
non-speech stretch ≥ 1 s before decoding (400 ms padding kept around speech,
so first/last syllables are untouched; timestamps stay on the original
timeline). A 10-min b-roll clip with 2 min of talk costs ~2 min, not 10.
--no-vad decodes everything (e.g. singing / music the VAD misses).

Options: --fast, --lang el (or auto), --model large-v3 (small with --fast),
         --device cpu, --compute int8, --threads 8, --chunk 3, --min-dur 1.2, --force, --no-vad
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _venv  # noqa: E402,F401
import json  # noqa: E402
import os  # noqa: E402
import re  # noqa: E402
import subprocess  # noqa: E402
import unicodedata  # noqa: E402
from datetime import datetime, timezone  # noqa: E402

import _audio as A  # noqa: E402

MEDIA_EXT = {".mov", ".mp4", ".m4a", ".wav", ".mp3", ".m4v"}
HALLUCINATIONS = [
    "σας ευχαριστω", "ευχαριστω", "ευχαριστω πολυ", "υποτιτλοι authorwave",
    "υποτιτλισμος authorwave", "thank you", "thanks for watching",
    "thank you for watching", "subtitles by the amaraorg community",
]
PREFIX_RE = re.compile(r"^[A-Za-z]{1,3}\d+[a-z]?_(.+)$")
HALLUCINATION_RE = re.compile(r"authorwave|υποτιτλ|amara\.org|subtitles by", re.I)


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


VAD = {"min_silence_duration_ms": 1000, "speech_pad_ms": 400}


def run(model, path, lang, fast=False, hotwords=None, vad=True):
    audio = A.load_audio(path)
    skip = {"vad_filter": True, "vad_parameters": VAD} if vad else {}
    db = A.envelope_db(audio)
    lv = A.Levels(db)
    onset = A.speech_onset(db, lv)
    dur = len(audio) / A.SR
    used = lang
    if fast:
        segments, info = model.transcribe(audio, language=lang, beam_size=1, without_timestamps=True,
                                          condition_on_previous_text=False, hotwords=hotwords, **skip)
        text = " ".join(seg.text.strip() for seg in segments).strip()
        return text, [], dur, onset, db, lv, (info.language if lang is None else lang)
    segments, info = model.transcribe(audio, language=lang, word_timestamps=True, hotwords=hotwords, **skip)
    words = []
    for seg in segments:
        for w in seg.words or []:
            if w.word.strip():
                words.append({"word": w.word.strip(), "start": round(w.start, 3), "end": round(w.end, 3)})
    if words and onset is not None and words[0]["start"] < onset - 0.05:
        # whisper glues leading silence onto the first word
        words[0]["start"] = round(min(onset, words[0]["end"] - 0.05), 3)
    text = " ".join(w["word"] for w in words)
    return text, words, dur, onset, db, lv, (info.language if used is None else used)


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
    p.add_argument("--fast", action="store_true", help="identification pass: small model, text only (see above)")
    p.add_argument("--model", help="default large-v3, or small with --fast")
    p.add_argument("--hotwords", help="brand/Latin names to bias toward, e.g. \"stanimeros.com\"")
    p.add_argument("--threads", type=int, default=8, help="CPU threads (M4: 8 is ~20%% faster than the default 4)")
    p.add_argument("--device", default="cpu")
    p.add_argument("--compute", default="int8", help="compute_type")
    p.add_argument("--chunk", type=int, default=3, help="words per subtitle chunk")
    p.add_argument("--min-dur", type=float, default=1.2, help="takes shorter than this are flagged")
    p.add_argument("--force", action="store_true", help="re-transcribe files already in --out")
    p.add_argument("--keep-hallucinations", action="store_true")
    p.add_argument("--no-vad", action="store_true", help="decode silence too (default: VAD skips it)")
    a = p.parse_args()
    lang = None if a.lang in ("auto", "") else a.lang
    if a.fast and a.subs_out:
        sys.exit("error: --fast has no word timestamps; it can't write --subs-out")
    a.model = a.model or ("small" if a.fast else "large-v3")
    files = collect(a.inputs)
    if not files:
        sys.exit("error: no media files found")

    existing = {}
    if a.out and a.out.exists():
        existing = json.loads(a.out.read_text(encoding="utf-8"))
    # a take renamed "<CODE>_<name>" by apply_takes.py is still "<name>" in the JSON
    def key(f):
        if f.name in existing:
            return f.name
        m = PREFIX_RE.match(f.name)
        return m.group(1) if m and m.group(1) in existing else None

    # a fast (text-only) entry still needs the deep pass; a deep entry satisfies both
    done = lambda f: key(f) is not None and (a.fast or existing[key(f)].get("pass") != "fast")  # noqa: E731
    todo = files if (a.subs_out or a.force) else [f for f in files if not done(f)]
    if a.subs_out and len(files) != 1:
        sys.exit("error: --subs-out takes exactly one media file")
    if not todo:
        print(f"✓ all {len(files)} file(s) already in {a.out} (use --force to redo)")
        return

    from faster_whisper import WhisperModel
    print(f"Loading faster-whisper {a.model} ({a.device}/{a.compute})...", file=sys.stderr)
    model = WhisperModel(a.model, device=a.device, compute_type=a.compute, cpu_threads=a.threads)

    for n, f in enumerate(todo, 1):
        print(f"[{n}/{len(todo)}] {f.name}", file=sys.stderr)
        text, words, dur, onset, db, lv, used_lang = run(model, f, lang, a.fast, a.hotwords, not a.no_vad)
        flags = flags_for(text, words, dur, db, lv, a.min_dur)
        if a.subs_out:
            subs = chunk(words, a.chunk)
            if not a.keep_hallucinations:
                subs = [s for s in subs if not (norm(s["text"]) in HALLUCINATIONS or HALLUCINATION_RE.search(s["text"]))
                        and s["end"] > s["start"]]
            a.subs_out.parent.mkdir(parents=True, exist_ok=True)
            a.subs_out.write_text(json.dumps(subs, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"✓ {len(subs)} chunks → {a.subs_out}" + (f"  (flags: {', '.join(flags)})" if flags else ""))
            for s in subs:
                print(f"  [{s['start']:.2f}–{s['end']:.2f}] {s['text']}")
            return
        existing[key(f) or f.name] = {
            "pass": "fast" if a.fast else "deep",
            "created": creation_time(f),
            "dur": round(dur, 3),
            "onset": None if onset is None else round(onset, 2),
            "lang": used_lang,
            "text": text,
            "words": [{"w": w["word"], "s": w["start"], "e": w["end"]} for w in words],
            "flags": flags,
        }
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(json.dumps(existing, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"    {text}" + (f"   [flags: {', '.join(flags)}]" if flags else ""), file=sys.stderr)
    print(f"✓ {len(todo)} transcribed → {a.out} ({len(existing)} total)")


if __name__ == "__main__":
    main()
