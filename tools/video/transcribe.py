#!/usr/bin/env python3
"""
transcribe.py — transcription with word times that sit on the sound.

  tools/video/transcribe.py <dir|files> --out <clip>/transcripts.json [--hotwords "brand.com"]   # batch
  tools/video/transcribe.py <media> --subs-out <subs.json>                                      # one clip
  tools/video/transcribe.py <dir|files> --out transcripts.json --align-only                     # re-align

Batch output: {"<file>": {created, dur, onset, text, words: [{w, s, e, p, s0, e0, a}], flags, aligned}};
incremental (files already in --out are skipped unless --force), rewritten after every file.

How (2026-12-15, measured on the 20261215 vlog):
  * whisper on the Apple GPU (mlx-whisper; faster-whisper on the CPU when mlx isn't there). The full-file pass
    uses large-v3-turbo (~10 s per minute of footage): it only has to FIND the lines — each take's subtitles
    are re-transcribed with large-v3 on that take alone (transcribe_slices, called by make_takes.py).
  * hesitations are written out: a prompt of Greek fillers makes whisper write «εεε / ε / μμ» as words instead
    of stretching the next word over them (_text.FILLER_PROMPT); they are never subtitled.
  * Greek words are FORCE-ALIGNED to the sound (_align.py, a Greek wav2vec2 CTC model): whisper's own times
    drift 0.1–1 s around hesitations and restarts. s0/e0 = whisper's times, a = alignment score (< 0.3: text
    and sound disagree — often a word whisper invented). --align-only re-aligns existing entries.
  * --fast: identification pass (small model, text only) for select_takes.py; --model to override.
  * hallucinations on near-silent / very short takes are flagged (flags: phrase / low-energy / too-short) and
    ignored by select_takes.py; --subs-out drops them.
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


SLICE_TRIES = ({"hallucination": True, "hot": True}, {"hallucination": False, "hot": True},
               {"hallucination": False, "hot": False})


def transcribe_slices(items, lang="el", hotwords=None, pad=0.3, model="large-v3"):
    """transcribe_slice for many ranges: [(audio, a, b, ref_words)] → [words] per range (ref_words =
    transcripts.json words of the long transcript inside the range), one whisper call each
    (model loaded once, ~5–10 s per take on the GPU, random seed fixed → the same result every run).
    Self-checked: whisper on short slices is unstable — on the 20261215 vlog every single setting broke some
    take (an empty take, the hotwords copied instead of the speech, half a take skipped, «σας ευχαριστούμε»
    invented). So each result is compared with ref_words (the long transcript's words for that range): unless
    ≥ 80 % of the reference was heard and ≥ 60 % of what was heard is in it, the next setting in SLICE_TRIES is
    tried; the best result is kept — and if none heard most of the take, the long transcript's words are used. Only words
    inside the range are kept; hesitation/hallucination phrases never reach the subtitles."""
    import difflib
    import numpy as np
    out = []
    for audio, a, b, ref in items:
        refn = [T.norm(w["w"]) for w in ref if T.norm(w["w"]) and not T.is_filler(w["w"])]
        best, best_r = [], -1.0
        for tr in SLICE_TRIES:
            try:
                import mlx.core as mx
                mx.random.seed(0)
            except ImportError:
                pass
            t0 = max(0.0, a - pad)
            seg = audio[int(t0 * A.SR): int((b + pad) * A.SR)]
            words, _, _ = whisper_words(seg, model, lang, prompt=T.FILLER_PROMPT, hotwords=hotwords if tr["hot"] else None,
                                        vad=False, hallucination=tr["hallucination"])
            ws = [{**w, "start": round(w["start"] + t0, 3), "end": round(w["end"] + t0, 3)} for w in drop_hallucinations(words)]
            ws = [w for w in ws if a - 0.15 <= (w["start"] + w["end"]) / 2 <= b + 0.1]
            got = [T.norm(w["word"]) for w in ws if T.norm(w["word"]) and not T.is_filler(w["word"])]
            if refn:  # recall: how much of the reference was heard (a skipped half-take fails); precision: no inventions
                same = sum(m.size for m in difflib.SequenceMatcher(None, got, refn).get_matching_blocks())
                rec, prec = same / len(refn), (same / len(got) if got else 0.0)
            else:
                rec = prec = 1.0 if got else 0.0
            r = min(rec, prec + 0.2)
            if r > best_r:
                best, best_r = ws, r
            if rec >= 0.8 and prec >= 0.6:
                break
        if refn and best_r < 0.6:
            # no setting heard most of the take (whisper on GPU is order-sensitive — 20261215 P2, a take that
            # starts mid-sentence, came back as its second half): the long transcript's words for the range
            out.append([dict(w) for w in ref])
            continue
        if lang == "el" and best:
            # align on the take ONLY (silence outside it): given the neighbouring speech, the aligner slid
            # «Δηλαδή αν έχει…» back onto the «…ύψος» before a take that starts mid-sentence (20261215 P2)
            i0, i1 = int(max(0.0, a - 0.02) * A.SR), int((b + 0.02) * A.SR)
            only = np.zeros_like(audio)
            only[i0:i1] = audio[i0:i1]
            best = align(only, best)
        out.append([word_json(w) for w in best])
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
    p.add_argument("--model", help="default large-v3-turbo, or small with --fast")
    p.add_argument("--hotwords", help="brand/Latin names to bias toward, e.g. \"stanimeros.com\"")
    p.add_argument("--force", action="store_true", help="re-transcribe files already in --out")
    p.add_argument("--align-only", action="store_true", help="(re-)align the existing deep entries of these files, no whisper run")
    a = p.parse_args()
    _heavy.heavy()  # one heavy job at a time on this machine
    lang = None if a.lang in ("auto", "") else a.lang
    if a.fast and a.subs_out:
        sys.exit("error: --fast has no word timestamps; it can't write --subs-out")
    # deep pass default = turbo: the long transcript only has to FIND the lines (and time the cuts after forced
    # alignment); each take's subtitles are re-transcribed with large-v3 by make_takes (transcribe_slice)
    a.model = a.model or ("small" if a.fast else "large-v3-turbo")
    files = collect(a.inputs)
    do_align = not a.fast and lang == "el"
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
    print(f"whisper {model} on {'the GPU (mlx)' if has_mlx() else 'the CPU (faster-whisper)'}", file=sys.stderr)

    for n, f in enumerate(todo, 1):
        print(f"[{n}/{len(todo)}] {f.name}", file=sys.stderr)
        text, words, dur, onset, db, lv, used_lang = run(model, f, lang, a.fast, a.hotwords, aligned=do_align)
        flags = flags_for(text, words, dur, db, lv, 1.2)
        if a.subs_out:
            subs = chunk([w for w in words if not T.is_filler(w["word"])], 3)  # hesitations: never subtitled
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
            "fillers": not a.fast,
            "flags": flags,
        }
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(json.dumps(existing, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"    {text}" + (f"   [flags: {', '.join(flags)}]" if flags else ""), file=sys.stderr)
    print(f"✓ {len(todo)} transcribed → {a.out} ({len(existing)} total)")


if __name__ == "__main__":
    main()
