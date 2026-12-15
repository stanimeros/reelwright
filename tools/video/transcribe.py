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

Hesitations are written out (deep pass): whisper gets a prompt of Greek fillers
(_text.FILLER_PROMPT), so «εεε / ε / μμ» come back as words with timestamps
instead of being swallowed into the next word's time — find_flaws.py and
make_takes.py --flaws cut them, subtitles never show them. --no-fillers = old
behaviour. Every deep word also keeps whisper's confidence ("p", 0..1).

Word times are FORCE-ALIGNED to the sound (deep pass, Greek; _align.py — a Greek wav2vec2 CTC model):
whisper's own times drift 0.1–1 s around hesitations and restarts (and it can place a word that isn't there).
Aligned words carry "s0"/"e0" (whisper's times) and "a" (0..1 alignment score; < 0.3 = text and sound
disagree — e.g. a word whisper invented). --no-align = whisper's times. --align-only re-aligns the deep entries
of existing transcripts without running whisper (a few seconds per take).

Speed (2026-12-15): whisper runs on the Apple GPU (mlx-whisper, --backend auto; CPU faster-whisper fallback).
The deep pass defaults to large-v3-turbo (≈ 7 s per minute of speech): the long transcript only has to find the
lines and time cuts after alignment — every take's subtitles are re-transcribed with large-v3 on that slice
(transcribe_slice, called by make_takes.py). --model large-v3 for a careful full pass.

Options: --fast, --lang el (or auto), --model large-v3-turbo (small with --fast), --backend auto|mlx|cpu,
         --device cpu, --compute int8, --threads 8, --chunk 3, --min-dur 1.2, --force, --no-vad, --no-fillers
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
import _text as T  # noqa: E402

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


def align(audio, words):
    """words [{word, start, end, p}] → forced-aligned start/end (_align.py); whisper's kept as s0/e0, score as a."""
    import _align as AL
    al = AL.align_words(audio, [{"w": w["word"], "s": w.get("s0", w["start"]), "e": w.get("e0", w["end"])} for w in words])
    for w, x in zip(words, al):
        if "a" in x:
            w["s0"], w["e0"] = x["s0"], x["e0"]
            w["start"], w["end"], w["a"] = x["s"], x["e"], x["a"]
    return words


MLX_REPOS = {"large-v3": "mlx-community/whisper-large-v3-mlx", "large-v3-turbo": "mlx-community/whisper-large-v3-turbo",
             "turbo": "mlx-community/whisper-large-v3-turbo", "small": "mlx-community/whisper-small-mlx"}
_cpu_models = {}


def has_mlx():
    try:
        import mlx_whisper  # noqa: F401
        return True
    except ImportError:
        return False


def whisper_words(audio, model_name, lang, prompt=None, hotwords=None, vad=True, text_only=False, backend="auto",
                  hallucination=True):
    """Transcribe a 16 kHz array → ([{word, start, end, p}], text, language). Backend "mlx" (Apple GPU,
    mlx-whisper: large-v3 ≈ 4× faster than faster-whisper on the CPU, same text — measured 60 s of Greek in
    14.8 s vs 58 s) when installed, else faster-whisper on the CPU (which skips silence ≥ 1 s with its VAD).
    Hotwords join the prompt on mlx."""
    use_mlx = backend == "mlx" or (backend == "auto" and has_mlx())
    if use_mlx:
        import mlx_whisper
        from faster_whisper.vad import VadOptions, get_speech_timestamps
        # no VAD clipping on the GPU: whisper pays a full 30 s window per clip, so 34 short speech spans took
        # 158 s vs 62 s for the whole 342 s file (20261215 IMG_1496); silent windows are cheap. A file with no
        # speech at all is still skipped. hallucination_silence_threshold drops «Υπότιτλοι AUTHORWAVE»-type
        # inventions in long silences (+8 s).
        if vad and not get_speech_timestamps(audio, VadOptions(**VAD)):
            return [], "", lang
        pr = " ".join(x for x in (prompt, hotwords) if x) or None
        r = mlx_whisper.transcribe(audio, path_or_hf_repo=MLX_REPOS.get(model_name, model_name), language=lang,
                                   word_timestamps=not text_only, initial_prompt=pr, condition_on_previous_text=False,
                                   verbose=None, **({} if text_only or not hallucination else {"hallucination_silence_threshold": 1.0}))
        if text_only:
            return [], " ".join(sg["text"].strip() for sg in r["segments"]).strip(), r.get("language", lang)
        words = [{"word": w["word"].strip(), "start": round(w["start"], 3), "end": round(w["end"], 3),
                  "p": round(w.get("probability", 1.0), 2)}
                 for sg in r["segments"] for w in sg.get("words", []) if w["word"].strip()]
        return words, " ".join(w["word"] for w in words), r.get("language", lang)
    from faster_whisper import WhisperModel
    name = "large-v3-turbo" if model_name == "turbo" else model_name
    if name not in _cpu_models:
        _cpu_models[name] = WhisperModel(name, device="cpu", compute_type="int8", cpu_threads=8)
    skip = {"vad_filter": True, "vad_parameters": VAD} if vad else {}
    if text_only:
        ss, info = _cpu_models[name].transcribe(audio, language=lang, beam_size=1, without_timestamps=True,
                                                condition_on_previous_text=False, hotwords=hotwords, **skip)
        return [], " ".join(sg.text.strip() for sg in ss).strip(), info.language
    ss, info = _cpu_models[name].transcribe(audio, language=lang, word_timestamps=True, hotwords=hotwords,
                                            initial_prompt=prompt, condition_on_previous_text=False, **skip)
    words = [{"word": w.word.strip(), "start": round(w.start, 3), "end": round(w.end, 3), "p": round(w.probability, 2)}
             for sg in ss for w in (sg.words or []) if w.word.strip()]
    return words, " ".join(w["word"] for w in words), info.language


def transcribe_slices(items, lang="el", hotwords=None, pad=0.3, gap=1.2, model="large-v3"):
    """transcribe_slice for many ranges in ONE whisper run: [(audio, a, b)] → [words] per range. The ranges
    (± pad) are glued with `gap` s of silence and transcribed once (large-v3, filler prompt), words are mapped
    back to their range by time and force-aligned on their own clip. Whisper's fixed ~5–10 s per call (it
    always decodes 30 s windows) made 10 short takes cost 92 s one by one (20261215)."""
    import numpy as np
    parts, offs, t = [], [], 0.0
    sil = np.zeros(int(gap * A.SR), dtype=np.float32)
    for audio, a, b in items:
        t0 = max(0.0, a - pad)
        seg = audio[int(t0 * A.SR): int((b + pad) * A.SR)]
        offs.append((t, t + len(seg) / A.SR, t0))
        parts += [seg, sil]
        t += (len(seg) + len(sil)) / A.SR
    if not parts:
        return []
    words, _, _ = whisper_words(np.concatenate(parts), model, lang, prompt=T.FILLER_PROMPT, hotwords=hotwords,
                                vad=False, hallucination=False)
    out = []
    for (audio, a, b), (g0, g1, t0) in zip(items, offs):
        ws = [{**w, "start": round(w["start"] - g0 + t0, 3), "end": round(min(w["end"], g1) - g0 + t0, 3)}
              for w in words if g0 - 0.05 <= (w["start"] + w["end"]) / 2 < g1]
        if lang == "el" and ws:
            ws = align(audio, ws)
        out.append([word_json(w) for w in ws])
    return out


def transcribe_slice(audio, a, b, lang="el", hotwords=None, pad=0.3, model="large-v3"):
    """Words heard in [a, b] s of a clip, whisper on that slice ALONE (large-v3, filler prompt, no context) +
    forced alignment — absolute times, transcripts.json word format. A short slice is transcribed far more
    faithfully than the same words inside a 6-minute file (20261215: a repeated «αγόρασα» and an «Αυτό» the
    long run dropped). Used by make_takes.py for each take's subtitles."""
    t0 = max(0.0, a - pad)
    seg = audio[int(t0 * A.SR): int((b + pad) * A.SR)]
    words, _, _ = whisper_words(seg, model, lang, prompt=T.FILLER_PROMPT, hotwords=hotwords, vad=False)
    for w in words:
        w["start"], w["end"] = round(w["start"] + t0, 3), round(w["end"] + t0, 3)
    if lang == "el" and words:
        words = align(audio, words)
    return [word_json(w) for w in words]


def run(model, path, lang, fast=False, hotwords=None, vad=True, fillers=True, aligned=True, backend="auto"):
    audio = A.load_audio(path)
    db = A.envelope_db(audio)
    lv = A.Levels(db)
    onset = A.speech_onset(db, lv)
    dur = len(audio) / A.SR
    words, text, used = whisper_words(audio, model, lang, prompt=T.FILLER_PROMPT if (fillers and not fast) else None,
                                      hotwords=hotwords, vad=vad, text_only=fast, backend=backend)
    if fast:
        return text, [], dur, onset, db, lv, used
    if aligned and words:
        words = align(audio, words)
    elif words and onset is not None and words[0]["start"] < onset - 0.05:
        # whisper glues leading silence onto the first word
        words[0]["start"] = round(min(onset, words[0]["end"] - 0.05), 3)
    text = " ".join(w["word"] for w in words)
    return text, words, dur, onset, db, lv, used


def word_json(w):
    """transcripts.json word: w/s/e (+ p whisper confidence, s0/e0 whisper times + a alignment score if aligned)."""
    out = {"w": w["word"], "s": w["start"], "e": w["end"]}
    for x in ("p", "s0", "e0", "a"):
        if x in w:
            out[x] = w[x]
    return out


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
    p.add_argument("--no-fillers", action="store_true", help="don't prompt whisper to write hesitations (εεε) out")
    p.add_argument("--backend", default="auto", choices=["auto", "mlx", "cpu"],
                   help="auto = Apple GPU via mlx-whisper when installed (≈4× faster), else faster-whisper on the CPU")
    p.add_argument("--no-align", action="store_true", help="keep whisper's word times (default for Greek: forced alignment)")
    p.add_argument("--align-only", action="store_true", help="(re-)align the existing deep entries of these files, no whisper run")
    a = p.parse_args()
    lang = None if a.lang in ("auto", "") else a.lang
    if a.fast and a.subs_out:
        sys.exit("error: --fast has no word timestamps; it can't write --subs-out")
    # deep pass default = turbo: the long transcript only has to FIND the lines (and time the cuts after forced
    # alignment); each take's subtitles are re-transcribed with large-v3 by make_takes (transcribe_slice)
    a.model = a.model or ("small" if a.fast else "large-v3-turbo")
    files = collect(a.inputs)
    do_align = not a.fast and not a.no_align and lang == "el"
    if a.align_only and not a.out:
        sys.exit("error: --align-only needs --out <transcripts.json>")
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
    if not todo and not a.align_only:
        print(f"✓ all {len(files)} file(s) already in {a.out} (use --force to redo)")
        return

    if a.align_only:
        n = 0
        for f in files:
            k = key(f)
            if k is None or existing[k].get("pass") != "deep":
                print(f"  - {f.name}: no deep transcript — skipped", file=sys.stderr)
                continue
            ws = [{"word": w["w"], "start": w["s"], "end": w["e"], **{x: w[x] for x in ("p", "s0", "e0") if x in w}}
                  for w in existing[k]["words"]]
            existing[k]["words"] = [word_json(w) for w in align(A.load_audio(f), ws)]
            existing[k]["aligned"] = True
            a.out.write_text(json.dumps(existing, ensure_ascii=False, indent=1), encoding="utf-8")
            n += 1
            print(f"  ✓ aligned {f.name}", file=sys.stderr)
        print(f"✓ {n} transcript(s) aligned → {a.out}")
        return

    model = a.model
    print(f"whisper {model} on {'the GPU (mlx)' if a.backend != 'cpu' and has_mlx() else 'the CPU (faster-whisper)'}", file=sys.stderr)

    for n, f in enumerate(todo, 1):
        print(f"[{n}/{len(todo)}] {f.name}", file=sys.stderr)
        text, words, dur, onset, db, lv, used_lang = run(model, f, lang, a.fast, a.hotwords, not a.no_vad, not a.no_fillers, do_align, a.backend)
        flags = flags_for(text, words, dur, db, lv, a.min_dur)
        if a.subs_out:
            subs = chunk([w for w in words if not T.is_filler(w["word"])], a.chunk)  # hesitations: never subtitled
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
            "words": [word_json(w) for w in words],
            "aligned": bool(do_align and words),
            "fillers": not a.fast and not a.no_fillers,
            "flags": flags,
        }
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(json.dumps(existing, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"    {text}" + (f"   [flags: {', '.join(flags)}]" if flags else ""), file=sys.stderr)
    print(f"✓ {len(todo)} transcribed → {a.out} ({len(existing)} total)")


if __name__ == "__main__":
    main()
