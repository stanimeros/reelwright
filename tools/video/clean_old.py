#!/usr/bin/env python3
"""
clean_old.py — delete the footage and renders of old reels, keep the code.

A project is one reel shoot of one client: `public/<client>/clips/<name>/`
(raw + prepared footage) and `out/<client>/<kind>/<name>/` (renders). Folders
whose names start with the same date (YYYYMMDD) belong to the same project,
so `clips/20261211` goes with `reel/20261211-a-invoices` and
`reel/20261211-b-editing`.

A project is old when its newest file and the date in its name are both more
than --days ago. Old projects are deleted, except the --keep most recent
projects overall, which always stay. Compositions in src/, briefs, screens,
logos and public/library are never touched, so an old reel's look stays
reusable; it just can't be rendered again.

  tools/video/clean_old.py                    # dry run: list what would go
  tools/video/clean_old.py --yes              # delete
  tools/video/clean_old.py --days 90 --keep 5

Dry run unless --yes. Safe to re-run.
"""
import argparse
import re
import shutil
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import ROOT  # noqa: E402

DATE = re.compile(r"^(\d{8})")


def project_folders():
    """(client, folder) for every clips/<name> and out/<kind>/<name> folder."""
    for clips in sorted((ROOT / "public").glob("*/clips")):
        client = clips.parent.name
        for d in sorted(clips.iterdir()):
            if d.is_dir():
                yield client, d
    for client_dir in sorted((ROOT / "out").iterdir() if (ROOT / "out").is_dir() else []):
        if not client_dir.is_dir():
            continue
        for kind in sorted(client_dir.iterdir()):
            if not kind.is_dir():
                continue
            for d in sorted(kind.iterdir()):
                if d.is_dir():
                    yield client_dir.name, d


def scan(folder):
    """(bytes, newest file mtime) of everything under folder."""
    size, newest = 0, folder.stat().st_mtime
    for f in folder.rglob("*"):
        if f.is_file() and not f.is_symlink():
            st = f.stat()
            size += st.st_size
            newest = max(newest, st.st_mtime)
    return size, newest


def name_time(name):
    m = DATE.match(name)
    if not m:
        return 0
    try:
        return datetime.strptime(m.group(1), "%Y%m%d").timestamp()
    except ValueError:
        return 0


def gb(n):
    return f"{n / 1e9:6.2f} GB"


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--days", type=int, default=60, help="age in days before a project is cleaned (default 60)")
    ap.add_argument("--keep", type=int, default=10, help="always keep this many most recent projects (default 10)")
    ap.add_argument("--yes", action="store_true", help="actually delete (default: dry run)")
    args = ap.parse_args()

    projects = {}  # (client, key) -> {"folders": [...], "size": n, "last": t}
    for client, folder in project_folders():
        m = DATE.match(folder.name)
        key = (client, m.group(1) if m else folder.name)
        size, newest = scan(folder)
        p = projects.setdefault(key, {"folders": [], "size": 0, "last": 0})
        p["folders"].append(folder)
        p["size"] += size
        p["last"] = max(p["last"], newest, name_time(folder.name))

    ranked = sorted(projects.items(), key=lambda kv: kv[1]["last"], reverse=True)
    cutoff = time.time() - args.days * 86400
    delete = [(k, p) for i, (k, p) in enumerate(ranked) if i >= args.keep and p["last"] < cutoff]
    keep = len(ranked) - len(delete)

    print(f"{len(ranked)} projects; keeping {keep} (last {args.keep} + anything newer than {args.days} days)")
    if not delete:
        print("nothing to clean")
        return 0

    total = 0
    for (client, key), p in delete:
        total += p["size"]
        when = datetime.fromtimestamp(p["last"]).strftime("%Y-%m-%d")
        print(f"\n{gb(p['size'])}  {client}/{key}  (last touched {when})")
        for f in p["folders"]:
            print(f"           {f.relative_to(ROOT)}")
    print(f"\n{'deleting' if args.yes else 'would free'} {gb(total).strip()} in {len(delete)} projects")

    if not args.yes:
        print("dry run — pass --yes to delete")
        return 0
    for _, p in delete:
        for f in p["folders"]:
            shutil.rmtree(f)
    print("done")
    return 0


if __name__ == "__main__":
    sys.exit(main())
