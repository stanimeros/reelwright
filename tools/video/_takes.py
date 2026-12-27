"""takes.js for every tool: one parser, one pause rule, one way from a composition id to its folder.

The pause rule (user, 2026-12-26/27) — used by make_takes (applies it), check_flow (judges it), check_cuts (never undoes it):
  inside a take   a quiet stretch ≥ GAP is closed, KEEP s of it stay (half on each side)
  between takes   LEAD s before the first voice, TAIL s after the last one has decayed
Don't write these numbers in another tool: import them.
"""
import re
import sys
from pathlib import Path

import numpy as np

import _audio as A
from _paths import ROOT

GAP, KEEP = 0.3, 0.2
LEAD, TAIL = 0.15, 0.3
QUIET_DB = 22  # quiet = this far under the take's loud level (its 85th percentile)

_PAIRS = r":\s*\[(?P<body>(?:\s*\[[^\]]*\]\s*,?)*)\s*\]"
CUTS_RE, TRIMS_RE = re.compile(r"\bcuts" + _PAIRS), re.compile(r"\btrims" + _PAIRS)
NUM_RE = re.compile(r"[\d.]+")
_SHOT = r'\{\s*src:\s*"(?P<src>[^"]+)",\s*from:\s*(?P<from>[\d.]+),\s*to:\s*(?P<to>[\d.]+)(?P<rest>[^}]*)\}'
SHOT_RE = re.compile(_SHOT)  # any shot, also in a hand-built .jsx
ENTRY_RE = re.compile(r'^\s*"?(?P<code>[\w-]+)"?:\s*' + _SHOT, re.M)  # a takes.js row
MEDIA_RE = re.compile(r'const MEDIA\s*=\s*"([^"]+)"')
VIDEO = (".mov", ".mp4", ".m4v")
CODE_PREFIX_RE = re.compile(r"^[A-Za-z]+\d*[a-z]?_(?=IMG_|VID_|PXL_)")


def pairs(rest, *keys):
    """[[a, b], …] of `cuts` / `trims` in a row's text, sorted (default: both)."""
    out = []
    for key in keys or ("cuts", "trims"):
        m = {"cuts": CUTS_RE, "trims": TRIMS_RE}[key].search(rest or "")
        if m:
            n = [float(x) for x in NUM_RE.findall(m["body"])]
            out += [[a, b] for a, b in zip(n[::2], n[1::2])]
    return sorted(out)


def put_pairs(rest, key, values):
    """The row's text with `key: [[a, b], …]` set (added at the end if it wasn't there)."""
    js = f"{key}: [" + ", ".join(f"[{a:g}, {b:g}]" for a, b in values) + "]"
    rx = {"cuts": CUTS_RE, "trims": TRIMS_RE}[key]
    return rx.sub(js, rest) if rx.search(rest or "") else (f"{rest}, {js}" if rest else js)


def merge(ranges):
    out = []
    for a, b in sorted(ranges):
        if out and a <= out[-1][1]:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return out


def split_overlaps(cuts, trims):
    """(cuts, trims) that never overlap: a cut touching a trim joins it (the parts between them must play forward)."""
    cuts, trims = merge(cuts), merge(trims)
    while hit := next((c for c in cuts if any(c[0] <= b and a <= c[1] for a, b in trims)), None):
        cuts.remove(hit)
        trims = merge([*trims, hit])
    return cuts, trims


def media_dir(text):
    """public/<MEDIA> of a takes.js / composition text, None without a MEDIA line."""
    m = MEDIA_RE.search(text)
    return ROOT / "public" / m[1] if m else None


def media_file(folder, src, exts=VIDEO + (".m4a", ".wav", ".mp3")):
    return next((p for p in sorted(folder.glob(f"{src}.*")) if p.suffix.lower() in exts), None) if folder else None


def warn_unread(text, name=""):
    """A row the tools can't parse must not vanish quietly (20261223-possible B12: `midStart` written between from and to)."""
    read = {m["code"] for m in ENTRY_RE.finditer(text)}
    for code in re.findall(r'^\s*"?([\w-]+)"?:\s*\{\s*src:', text, re.M):
        if code not in read:
            print(f"  ! {name} {code}: row not read, so NOT checked. Write it as {{ src, from, to, …the rest }}", file=sys.stderr)


def load(path):
    """takes.js → [{code, src, from, to, rest, gaps, media}] in file order (gaps = cuts + trims; media None if missing)."""
    text = Path(path).read_text(encoding="utf-8")
    warn_unread(text, Path(path).parent.name)
    folder = media_dir(text)
    return [{"code": m["code"], "src": m["src"], "from": float(m["from"]), "to": float(m["to"]), "rest": m["rest"],
             "gaps": pairs(m["rest"]), "media": media_file(folder, m["src"])} for m in ENTRY_RE.finditer(text)]


def clip_entry(transcripts, stem):
    """transcripts.json entry of a media stem, with or without its script-code prefix (A1_IMG_1234 = IMG_1234)."""
    want = CODE_PREFIX_RE.sub("", stem).lower()
    return next((e for k, e in transcripts.items() if CODE_PREFIX_RE.sub("", Path(k).stem).lower() == want), None)


def quiet_gaps(db, lv, t0, t1, gaps=(), gap=GAP):
    """Quiet stretches ≥ `gap` s left inside a take as it plays (cuts/trims taken out) → [(start, end, s heard)].
    The soft start of the next word (σ/φ/θ) counts as speech."""
    a, b = int(round(t0 / A.HOP)), min(len(db), int(round(t1 / A.HOP)))
    seg = db[a:b]
    if not len(seg):
        return []
    quiet = seg < np.percentile(seg, 85) - QUIET_DB
    loud = np.where(~quiet)[0]
    live = np.ones(len(seg), bool)
    for x, y in gaps:
        live[max(0, round((x - t0) / A.HOP)): max(0, round((y - t0) / A.HOP))] = False
    out, run = [], []
    for p in [*np.where(live)[0], None]:
        if p is not None and quiet[p]:
            run.append(p)
            continue
        if run and p is not None and run[0] > loud[0]:
            soft = A.soft_onset(db, a + p, lv, max_back=0.15) - a
            run = [q for q in run if q < soft]
            if len(run) * A.HOP >= gap - 1e-9:
                out.append((round(t0 + run[0] * A.HOP, 2), round(t0 + (run[-1] + 1) * A.HOP, 2), round(len(run) * A.HOP, 2)))
        run = []
    return out


def close_gaps(db, lv, t0, t1, gaps=(), words=()):
    """The rule applied: `gaps` + a trim over every quiet stretch still open. A stretch with a word in it is left alone
    (a whispered word is not a pause). → (trims to add, stretches skipped)"""
    add, skipped = [], []
    for s, e, _ in quiet_gaps(db, lv, t0, t1, gaps):
        cut = [round(s + KEEP / 2, 2), round(e - KEEP / 2, 2)]
        if any(cut[0] < (w["s"] + w["e"]) / 2 < cut[1] and not any(x <= (w["s"] + w["e"]) / 2 <= y for x, y in gaps) for w in words):
            skipped.append((s, e))
        else:
            add.append(cut)
    return add, skipped


def reel_dir(comp):
    """Composition id → its source folder: <client>-reel-<folder>[-version], the longest folder name that fits
    (20261211-a-invoices → 20261211, 20261223-four → 20261223-four). None if there is none."""
    client, _, name = comp.partition("-reel-")
    base = ROOT / "src" / client / "compositions" / "reel"
    parts = name.split("-")
    return next((d for n in range(len(parts), 0, -1) if (d := base / "-".join(parts[:n])).is_dir()), None) if name else None
