"""Forced alignment of transcript words to the audio — whisper's own word times drift 0.1–1 s around
hesitations, coughs and restarts, which is exactly where cuts matter (20261215: «drone» lost its last syllable,
«Δηλαδή» started inside «ύψος», an «εεε» cut ate «είναι»).

  align_words(audio, words, sr=16000) -> words with "s"/"e" replaced by aligned times, "s0"/"e0" = whisper's,
                                         "a" = alignment confidence 0..1 (low = text and sound disagree there)

Model: jonatasgrosman/wav2vec2-large-xlsr-53-greek (the one WhisperX uses for Greek; CTC over Greek capitals,
"|" between words; ~1.2 GB, downloaded once to the Hugging Face cache). The multilingual torchaudio MMS_FA
aligner was tried first: with Greek romanized to Latin it drifted a whole word in «…αγόρασα και ουσιαστικά
είναι…» — this one spells Greek natively.
How: words are grouped into chunks at whisper gaps ≥ 0.6 s (≤ 25 s each, padded 0.4 s); every chunk's audio is
run through the model once (CPU, a few seconds per take) and the chunk's text — Greek capitals, Latin words
and digits spelled the way they're said (spell()) — is force-aligned to it with "|" between words.
CTC spikes are narrow: a word's span is from its first to its last letter's frames. Exact cut points are then
taken from the sound between neighbouring words (_audio.word_dip / quiet) by the callers.
deps: torch, torchaudio, transformers (requirements.txt).
"""
import re
import unicodedata

import numpy as np

SR = 16000
MODEL = "jonatasgrosman/wav2vec2-large-xlsr-53-greek"
_LAT = {"a": "Α", "b": "ΜΠ", "c": "Κ", "d": "ΝΤ", "e": "Ε", "f": "Φ", "g": "ΓΚ", "h": "Χ", "i": "Ι", "j": "ΤΖ",
        "k": "Κ", "l": "Λ", "m": "Μ", "n": "Ν", "o": "Ο", "p": "Π", "q": "Κ", "r": "Ρ", "s": "Σ", "t": "Τ",
        "u": "ΟΥ", "v": "Β", "w": "ΓΟΥ", "x": "ΞΙ", "y": "Ι", "z": "Ζ"}
_ONES = ["μηδέν", "ένα", "δύο", "τρία", "τέσσερα", "πέντε", "έξι", "επτά", "οκτώ", "εννιά", "δέκα", "έντεκα", "δώδεκα"]
_TENS = {1: "δέκα", 2: "είκοσι", 3: "τριάντα", 4: "σαράντα", 5: "πενήντα", 6: "εξήντα", 7: "εβδομήντα", 8: "ογδόντα", 9: "ενενήντα"}
_HUND = {1: "εκατό", 2: "διακόσια", 3: "τριακόσια", 4: "τετρακόσια", 5: "πεντακόσια", 6: "εξακόσια", 7: "επτακόσια",
         8: "οκτακόσια", 9: "εννιακόσια"}
_m = None


def num_el(n):
    """0–9999 in Greek words (how a number in a transcript is SAID: «50» → «πενήντα»)."""
    if n < 13:
        return _ONES[n]
    if n < 100:
        t, o = divmod(n, 10)
        return _TENS[t] + ("" if o == 0 else " " + _ONES[o])
    if n < 1000:
        h, r = divmod(n, 100)
        return ("εκατόν" if h == 1 and r else _HUND[h]) + ("" if r == 0 else " " + num_el(r))
    th, r = divmod(n, 1000)
    return ("χίλια" if th == 1 else num_el(th) + " χιλιάδες") + ("" if r == 0 else " " + num_el(r))


def spell(word):
    """A transcript word as the model's letters: Greek capitals (accents kept, final ς → Σ), Latin letters by
    sound (drone → ΝΤΡΟΝΕ — rough, but the aligner only needs the right neighbourhood), digits as Greek words."""
    out = []
    for tok in re.findall(r"\d+|[^\d]+", word):
        if tok.isdigit():
            out.append(num_el(int(tok)) if len(tok) <= 4 else " ".join(_ONES[int(c)] for c in tok))
        else:
            out.append(tok)
    s = unicodedata.normalize("NFC", " ".join(out)).upper().replace("Σ", "Σ")
    res = []
    for c in s:
        if c.lower() in _LAT:
            res.append(_LAT[c.lower()])
        else:
            res.append(c)
    return re.sub(r"[^Ͱ-Ͽἀ-῿ ]", "", "".join(res)).replace("ς", "Σ").strip()


def _load():
    global _m
    if _m is None:
        import torch
        from transformers import Wav2Vec2ForCTC, Wav2Vec2Processor
        torch.set_num_threads(8)
        proc = Wav2Vec2Processor.from_pretrained(MODEL)
        model = Wav2Vec2ForCTC.from_pretrained(MODEL).eval()
        dev = "cpu"  # measured: the Apple GPU (mps) was slower for this model (40 s vs 27 s for 6 clips)
        _m = (proc, model.to(dev), proc.tokenizer.get_vocab(), dev)
    return _m


def _chunks(words, gap=0.6, max_len=25.0):
    out, cur = [], []
    for k, w in enumerate(words):
        if cur and (w["s"] - words[cur[-1]]["e"] >= gap or w["e"] - words[cur[0]]["s"] > max_len):
            out.append(cur)
            cur = []
        cur.append(k)
    if cur:
        out.append(cur)
    return out


def align_words(audio, words, sr=SR, pad=0.4):
    """Words [{w, s, e, ...}] (whisper times) → same list with aligned s/e (see module doc)."""
    import torch
    import torchaudio.functional as AF
    if not words:
        return words
    proc, model, vocab, dev = _load()
    blank, sep = vocab["<pad>"], vocab["|"]
    out = [dict(w) for w in words]
    for idx in _chunks(words):
        t0 = max(0.0, words[idx[0]]["s"] - pad)
        t1 = min(len(audio) / sr, words[idx[-1]]["e"] + pad)
        seg = np.ascontiguousarray(audio[int(t0 * sr): int(t1 * sr)], dtype=np.float32)
        if len(seg) < sr * 0.2:
            continue
        iv = proc(seg, sampling_rate=sr, return_tensors="pt").input_values.to(dev)
        with torch.inference_mode():
            emission = torch.log_softmax(model(iv).logits, dim=-1).float().cpu()
        tokens, spans_for = [], []
        for k in idx:
            letters = [vocab[c] for c in spell(words[k]["w"]).replace(" ", "|") if c in vocab]
            if not letters:  # nothing alignable (punctuation only): keep whisper's times
                continue
            if tokens:
                tokens.append(sep)
            spans_for.append((k, len(tokens), len(tokens) + len(letters)))
            tokens += letters
        if not tokens or len(tokens) > emission.shape[1]:
            continue
        try:
            ali, scores = AF.forced_align(emission, torch.tensor([tokens], dtype=torch.int32), blank=blank)
        except Exception:  # noqa: BLE001 — impossible alignment: keep whisper's times for this chunk
            continue
        spans = AF.merge_tokens(ali[0], scores[0].exp(), blank=blank)
        if len(spans) != len(tokens):
            continue
        frame = (t1 - t0) / emission.shape[1]
        for k, a, b in spans_for:
            ts = spans[a:b]
            w = out[k]
            w["s0"], w["e0"] = w.get("s0", w["s"]), w.get("e0", w["e"])
            w["s"] = round(t0 + ts[0].start * frame, 3)
            w["e"] = round(t0 + ts[-1].end * frame, 3)
            w["a"] = round(float(np.mean([t.score for t in ts])), 2)
    return out


def hear(audio, a, b, sr=SR):
    """What the Greek CTC model hears in [a, b] s (greedy decode, ~50 ms on CPU): Greek capitals, words split
    on "|". The fast "ear" for check_cuts.py --listen — whisper-large took ~7 s per edge."""
    import torch
    proc, model, vocab, dev = _load()
    seg = np.ascontiguousarray(audio[int(max(0.0, a) * sr): int(b * sr)], dtype=np.float32)
    if len(seg) < sr * 0.1:
        return []
    iv = proc(seg, sampling_rate=sr, return_tensors="pt").input_values.to(dev)
    with torch.inference_mode():
        ids = model(iv).logits[0].argmax(-1).cpu().tolist()
    inv = {v: k for k, v in vocab.items()}
    out, prev = [], None
    for i in ids:
        if i != prev and i != vocab["<pad>"]:
            out.append(inv[i])
        prev = i
    text = "".join(out).replace("|", " ")
    return [w for w in re.sub(r"[^\u0370-\u03FF\u1F00-\u1FFF ]", "", text).split() if w]

