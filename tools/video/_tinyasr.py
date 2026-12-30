"""tinyasr (github.com/dkaraush/tinyasr, Apache-2.0): transcribe.py's fallback when Cohere can't run.

~34 MB per language model, runs on the CPU through Node (WebAssembly, no install), ~4–6 s per minute of footage.
Its word times are ~0.1 s off, it drops hesitations and it guesses a word that is cut in half.

- Files are downloaded once to ~/.cache/reelwright/tinyasr, from one pinned commit, checked by SHA-256.
- Greedy decoding: the default beam search loses sentences (see _tinyasr.mjs).
- `listen()` re-hears every stretch of speech that got no words, on its own (`holes`).
"""
import hashlib
import json
import os
import subprocess
import tempfile
import urllib.request
from pathlib import Path

import numpy as np

import _audio as A

COMMIT = "c2e03f26442ab2e4b9e14c3919a85eede2f86d84"
URL = f"https://raw.githubusercontent.com/dkaraush/tinyasr/{COMMIT}/"
CACHE = Path.home() / ".cache" / "reelwright" / "tinyasr" / COMMIT[:12]
WASM = "web/tinyasr-relaxed.wasm"
VAD = "models/silero_vad.onnx.gz"
SHA = {
    WASM: "02f5b68c069a71596817992adfdfeb1657e979b39fdb9463c48ecbef7acf1e1d",
    VAD: "4f4fd094f7d05a852d037c5c190c91fd2c0b87047f4f788da63ad7322e7fbc13",
    "models/el.tzf.gz": "d3f8672c1908d2bcc34c92ee33b32ea89deea0c0e94559b923d5b4a7f3cc2361",
    "models/en-es-it-pt.tzf.gz": "7f2dcfcf16abd076769291aff538afa48ae08697c1ec69b90c7b9896f28b2e20",
}
MODELS = {"el": "models/el.tzf.gz", **{x: "models/en-es-it-pt.tzf.gz" for x in ("en", "es", "it", "pt")}}
HOLE = 0.8  # s of speech without a word that is worth hearing again


def supports(lang):
    return lang in MODELS


def _file(name):
    """Local path of a repo file, downloaded and checked on first use."""
    p = CACHE / Path(name).name
    if not p.exists():
        with urllib.request.urlopen(URL + name, timeout=60) as r:
            data = r.read()
        if hashlib.sha256(data).hexdigest() != SHA[name]:
            raise RuntimeError(f"tinyasr: {name} does not match its checksum")
        CACHE.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name(f"{p.name}.{os.getpid()}")
        tmp.write_bytes(data)
        tmp.replace(p)
    return str(p)


def _run(audios, lang):
    with tempfile.TemporaryDirectory() as d:
        files = []
        for i, a in enumerate(audios):
            files.append(f"{d}/{i}.f32")
            np.asarray(a, dtype="<f4").tofile(files[-1])
        cmd = ["node", str(Path(__file__).with_suffix(".mjs")), _file(WASM), _file(MODELS[lang]), _file(VAD), lang, *files]
        r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(f"tinyasr: {r.stderr.strip()[-400:]}")
    return [[{"word": w["text"].strip(), "start": round(w["start"], 3), "end": round(w["end"], 3)}
             for w in json.loads(line) if w["text"].strip()] for line in r.stdout.splitlines()]


def holes(audio, words):
    """[(a, b)] stretches of speech (Silero VAD) of at least HOLE seconds that no word covers."""
    out = []
    for t, end in A.speech_spans(audio, min_silence=0.3, pad=0):
        for w in words:
            if w["end"] <= t or w["start"] >= end:
                continue
            if w["start"] - t >= HOLE:
                out.append((t, w["start"]))
            t = max(t, w["end"])
        if end - t >= HOLE:
            out.append((t, end))
    return out


def listen(audio, lang):
    """[{word, start, end}] of a 16 kHz array; speech that got no words is heard a second time on its own."""
    words = _run([audio], lang)[0]
    gaps = holes(audio, words)
    if gaps:
        starts = [max(0.0, a - 0.2) for a, _ in gaps]
        again = _run([audio[int(s * A.SR):int((b + 0.2) * A.SR)] for s, (_, b) in zip(starts, gaps)], lang)
        for s, (a, b), ws in zip(starts, gaps, again):
            for w in ws:
                w = {**w, "start": round(w["start"] + s, 3), "end": round(w["end"] + s, 3)}
                if a - 0.1 <= (w["start"] + w["end"]) / 2 <= b + 0.1:
                    words.append(w)
        words.sort(key=lambda w: w["start"])
    if words:  # it ends a finished line with a comma; select_takes.py reads that as a take that trails off
        words[-1]["word"] = words[-1]["word"].rstrip(",") or words[-1]["word"]
    return words
