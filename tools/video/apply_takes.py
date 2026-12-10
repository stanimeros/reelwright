#!/usr/bin/env python3
"""
apply_takes.py — apply a reviewed keep.tsv (from select_takes.py): rename each
kept take to "<CODE>_<name>.<ext>" and move every other take into _rejected/.

  tools/video/apply_takes.py <keep.tsv> <takes_dir> [--dry-run]

  keep.tsv   "<CODE>\\t<take stem>" lines (# comments and blank lines ignored)
  takes_dir  folder with the takes; <takes_dir>/_rejected/ is searched too, so
             a take rejected on an earlier run can be promoted back

Idempotent: a take already named "<CODE>_<name>" stays; re-running with an
edited keep.tsv renames/moves only what changed. Never deletes anything.
Exit 1 if a kept take can't be found.
"""
import argparse
import re
import sys
from pathlib import Path

MEDIA_EXT = {".mov", ".mp4", ".m4a", ".wav", ".m4v"}
PREFIX_RE = re.compile(r"^[A-Za-z]{1,3}\d+[a-z]?_(.+)$")


def base_stem(f):
    m = PREFIX_RE.match(f.stem)
    return m.group(1) if m else f.stem


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("keep", type=Path)
    p.add_argument("takes_dir", type=Path)
    p.add_argument("--dry-run", action="store_true", help="print what would happen")
    a = p.parse_args()

    keep = {}
    for ln in a.keep.read_text(encoding="utf-8").splitlines():
        ln = ln.strip()
        if not ln or ln.startswith("#"):
            continue
        code, stem = ln.split("\t")[:2]
        keep[stem.strip()] = code.strip()

    rej = a.takes_dir / "_rejected"
    files = [f for d in (a.takes_dir, rej) if d.is_dir() for f in sorted(d.iterdir())
             if f.is_file() or f.is_symlink()]
    files = [f for f in files if f.suffix.lower() in MEDIA_EXT and not f.name.startswith(".")]
    by_stem = {}
    for f in files:
        by_stem.setdefault(base_stem(f), []).append(f)
        by_stem.setdefault(f.stem, []).append(f)

    moves, missing = [], []
    for stem, code in keep.items():
        cands = by_stem.get(stem) or []
        if not cands:
            missing.append(f"{code}\t{stem}")
            continue
        f = cands[0]
        dest = a.takes_dir / f"{code}_{base_stem(f)}{f.suffix}"
        if f != dest:
            moves.append((f, dest))
    kept_bases = set(keep)
    for f in files:
        if base_stem(f) in kept_bases or f.stem in kept_bases:
            continue
        dest = rej / f"{base_stem(f)}{f.suffix}"  # drop a stale code prefix
        if f != dest:
            moves.append((f, dest))

    if missing:
        print("error: kept take(s) not found in " + str(a.takes_dir) + ":\n  " + "\n  ".join(missing), file=sys.stderr)
        sys.exit(1)
    seen = {}
    for src, dst in moves:
        if dst.exists() and dst != src:
            sys.exit(f"error: {dst} already exists (won't overwrite)")
        # rename() silently replaces, so two files must never share a target
        if dst in seen:
            sys.exit(f"error: {seen[dst]} and {src} would both become {dst} (won't overwrite)")
        seen[dst] = src
    for src, dst in moves:
        print(f"  {src.relative_to(a.takes_dir)} → {dst.relative_to(a.takes_dir)}")
        if not a.dry_run:
            dst.parent.mkdir(parents=True, exist_ok=True)
            src.rename(dst)
    n_keep = len(keep)
    print(f"{'(dry run) ' if a.dry_run else ''}✓ {n_keep} kept, {len(moves)} file(s) {'to move' if a.dry_run else 'moved'}"
          + ("" if moves else " — already applied"))


if __name__ == "__main__":
    main()
