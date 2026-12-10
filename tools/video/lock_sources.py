#!/usr/bin/env python3
"""
lock_sources.py — make the composition sources read-only so Remotion Studio
can't write visual edits into them (dragging a sequence in the timeline saved
`<TransitionSeries from={82} hidden>` into a reel and broke it; Remotion has
no setting to turn that off). Agents unlock, edit, lock again.

  tools/video/lock_sources.py lock   [paths…]   # default: src/
  tools/video/lock_sources.py unlock [paths…]
  tools/video/lock_sources.py status [paths…]

Only code/data files are touched (.jsx .js .ts .tsx .json); permissions are
not tracked by git, so this is local to this checkout. Studio shows an error
instead of saving when it tries to write a locked file — drag all you like,
then reload. Safe to re-run.
"""
import argparse
import os
import stat
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import ROOT  # noqa: E402

EXTS = {".jsx", ".js", ".ts", ".tsx", ".json"}
WRITE = stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH


def files(paths):
    for p in paths:
        p = (ROOT / p) if not Path(p).is_absolute() else Path(p)
        if p.is_file():
            yield p
        else:
            yield from (f for f in p.rglob("*") if f.is_file() and f.suffix in EXTS)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("action", choices=["lock", "unlock", "status"])
    ap.add_argument("paths", nargs="*", default=["src"])
    a = ap.parse_args()
    fs = list(files(a.paths))
    if not fs:
        sys.exit(f"✗ no source files under {', '.join(a.paths)}")
    locked = [f for f in fs if not os.stat(f).st_mode & stat.S_IWUSR]
    if a.action == "status":
        print(f"✓ {len(locked)}/{len(fs)} file(s) locked (read-only) under {', '.join(a.paths)}")
        return
    for f in fs:
        mode = os.stat(f).st_mode
        os.chmod(f, mode & ~WRITE if a.action == "lock" else mode | stat.S_IWUSR)
    print(f"✓ {a.action}ed {len(fs)} file(s) under {', '.join(a.paths)}"
          + (" — Studio can't save edits into them; unlock to edit" if a.action == "lock" else ""))


if __name__ == "__main__":
    main()
