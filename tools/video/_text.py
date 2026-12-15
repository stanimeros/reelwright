"""Shared word helpers for transcripts (no third-party deps).

FILLER_PROMPT — whisper's initial_prompt for the deep pass: a run of Greek fillers makes whisper WRITE the
  hesitations it normally drops («Εεε,», «Ε,», «Μμ») as words with timestamps, instead of silently stretching
  the next word over them (tested 2026-12-15: «Εεε,» 18.26–18.78 appeared, plain run had «τουλάχιστον» start
  at 19.70 with the «εεε» invisible). Costs nothing; the rest of the text is unchanged.
is_filler(word)  — a pure hesitation sound (εεε, ε, εμ, μμ, ααα, ehm, uh, um…): safe to cut and never subtitled.
SOFT_FILLERS      — real words used as fillers (λοιπόν, ουσιαστικά, δηλαδή…): flagged for review, never auto-cut.
norm(word)        — lower case, no accents, letters/digits only.
"""
import re
import unicodedata

FILLER_PROMPT = "Εεε, λοιπόν... μμ, δηλαδή, εεε, ναι. Εμ, οπότε, ε, ουσιαστικά."

_HES_RE = re.compile(r"^(ε+|ε+μ+|μ+|α+|αα+χ|ε+χ|eh+m*|e+|u+h+|u+m+|h+m+|m+)$")
SOFT_FILLERS = {"λοιπον", "ουσιαστικα", "δηλαδη", "οποτε", "καλα", "εντασει", "ας", "πως", "τελος παντων"}


def norm(s):
    s = unicodedata.normalize("NFD", s or "")
    s = "".join(c for c in s if unicodedata.category(c) != "Mn").lower()
    return re.sub(r"[^\w]", "", s)


def is_filler(word):
    n = norm(word)
    return bool(n) and bool(_HES_RE.match(n))
