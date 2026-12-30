"""Shared word helpers for transcripts (no third-party deps).

is_filler(word)  — a pure hesitation sound (εεε, ε, εμ, μμ, ααα, ehm, uh, um…): safe to cut and never subtitled.
SOFT_FILLERS      — real words used as fillers (λοιπόν, ουσιαστικά, δηλαδή…): flagged for review, never auto-cut.
norm(word)        — lower case, no accents, letters/digits only.
chunk(words, size) — subtitle chunks of `size` words (make_takes.py has its own, by phrase).
"""
import re
import unicodedata

_HES_RE = re.compile(r"^(ε+|ε+μ+|μ+|α+|αα+χ|ε+χ|eh+m*|e+|u+h+|u+m+|h+m+|m+)$")
SOFT_FILLERS = {"λοιπον", "ουσιαστικα", "δηλαδη", "οποτε", "καλα", "εντασει", "ας", "πως", "τελος παντων"}


def norm(s):
    s = unicodedata.normalize("NFD", s or "")
    s = "".join(c for c in s if unicodedata.category(c) != "Mn").lower()
    return re.sub(r"[^\w]", "", s)


def is_filler(word):
    n = norm(word)
    return bool(n) and bool(_HES_RE.match(n))


def chunk(words, size):
    out = []
    for i in range(0, len(words), size):
        c = words[i:i + size]
        out.append({"start": c[0]["start"], "end": c[-1]["end"],
                    "text": " ".join(w["word"] for w in c), "words": c})
    return out
