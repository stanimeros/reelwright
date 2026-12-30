"""Cohere Transcribe 2 (Apache-2.0) on the Apple GPU: words, hesitations and word times in ONE pass, for transcribe.py.

2.6 GB, downloaded once to the Hugging Face cache; ~6–10 s per minute of footage on an M4.
Languages: ar de el en es fr it ja ko nl pl pt vi zh, or "auto".
- "verbatim" mode writes hesitations («εμ») and repeated words out; they are never subtitled (_text.is_filler).
- Word times sit on the sound (measured on 2 long Greek videos against the old wav2vec2 alignment: starts ~0.045 s
  earlier, ends within 0.02 s), so there is no separate alignment step and check_cuts.py trusts them.
"""
import logging
import os

import numpy as np

REPO, REVISION = "mlx-community/cohere-transcribe-2.0-8bit", "062c60e1cbad7fdb2591235b569fb8ba6b709f8b"
LANGS = {"ar", "de", "el", "en", "es", "fr", "it", "ja", "ko", "nl", "pl", "pt", "vi", "zh", "auto"}
_model = None


def _load():
    global _model
    if _model is None:
        os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
        logging.getLogger("transformers").setLevel(logging.ERROR)
        from huggingface_hub import snapshot_download
        from mlx_audio.stt import load
        _model = load(snapshot_download(REPO, revision=REVISION))
    return _model


def listen(audio, lang):
    """[{word, start, end}] of a 16 kHz mono array."""
    if lang not in LANGS:
        raise RuntimeError(f"Cohere Transcribe has no language {lang!r}")
    r = _load().generate(np.ascontiguousarray(audio, dtype=np.float32), language=lang, transcript_mode="verbatim",
                         word_timestamps=True)
    return [{"word": w["word"].strip(), "start": round(float(w["start"]), 3), "end": round(float(w["end"]), 3)}
            for s in r.segments for w in s.get("words", []) if w["word"].strip()]
