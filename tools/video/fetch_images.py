#!/usr/bin/env python3
"""
fetch_images.py — find freely licensed photos on Wikimedia Commons for a reel's
visuals (one picture per spoken line), keep who made them and under which
licence, and print the credit lines for the post caption.

  tools/video/fetch_images.py search <name> "<query>" --dir <images dir> [--n 8] [--width 1600]
  tools/video/fetch_images.py pick <name> <k> --dir <images dir> [--as <other name>]
  tools/video/fetch_images.py credits --dir <images dir>

search   Commons file search (photos/drawings only: jpg/png/webp/tif), keeps
         licences anyone may reuse with a credit — public domain, CC0, CC BY,
         CC BY-SA (no NC/ND, no fair use) — downloads up to --n candidates
         (scaled to --width px wide) into <dir>/_candidates/<name>/ and writes
         <dir>/_candidates/<name>/sheet.jpg (numbered, with size + licence):
         open the sheet, choose by eye. Query in English (Commons is English-
         indexed), concrete nouns work best ("Socrates bust marble").
pick     copies candidate k to <dir>/<name>.jpg and records its credit in
         <dir>/credits.json (re-pick overwrites that name's entry).
credits  one line per picked image: «name: title — author, licence» + the
         caption-ready block (CC BY / BY-SA require the credit; PD/CC0 listed
         as courtesy).

Network: the public Commons API (commons.wikimedia.org/w/api.php) with a
generic User-Agent; nothing about the user is sent. Re-running search with
the same name replaces that name's candidates only.
"""
import argparse
import html
import json
import re
import shutil
import sys
import time
import urllib.parse
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _venv  # noqa: E402,F401
import cv2  # noqa: E402

import _frames as F  # noqa: E402

API = "https://commons.wikimedia.org/w/api.php"
UA = "reelwright-fetch-images/1.0 (video tooling; https://commons.wikimedia.org)"
OK_LICENCE = re.compile(r"^(public domain|pd|cc0|cc[ -]by(-sa)?( \d(\.\d)?)?)", re.I)
EXT = (".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff")


def _get(url, params=None):
    if params:
        url += "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    for attempt in range(5):  # Wikimedia answers 429 when requests come too fast: back off
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code != 429 or attempt == 4:
                raise
            time.sleep(5 * (attempt + 1))


def _plain(s):
    s = re.sub(r"<[^>]+>", "", html.unescape(s or ""))
    return re.sub(r"\s+", " ", s).strip()


def search(query, n, width):
    params = {
        "action": "query", "format": "json", "generator": "search", "gsrnamespace": 6,
        "gsrsearch": f"{query} filetype:bitmap", "gsrlimit": max(30, n * 4),
        "prop": "imageinfo", "iiprop": "url|size|extmetadata|mime", "iiurlwidth": width,
    }
    for attempt in range(10):  # Commons search answers "too busy" now and then (for minutes at busy hours): back off and retry
        data = json.loads(_get(API, params))
        if "error" not in data:
            break
        print(f"  Commons: {data['error'].get('info')} — retry {attempt + 1}")
        time.sleep(min(30, 4 * (attempt + 1)))
    else:
        sys.exit(f"error: Commons API: {data['error'].get('info')}")
    pages = sorted(data.get("query", {}).get("pages", {}).values(), key=lambda p: p.get("index", 0))
    out = []
    for p in pages:
        ii = (p.get("imageinfo") or [{}])[0]
        title = p.get("title", "")
        if not title.lower().endswith(EXT):
            continue
        meta = ii.get("extmetadata", {})
        lic = _plain(meta.get("LicenseShortName", {}).get("value"))
        if not OK_LICENCE.match(lic) or re.search(r"\b(nc|nd)\b", lic, re.I):
            continue
        out.append({
            "title": title.removeprefix("File:"),
            "page": ii.get("descriptionurl"),
            "url": ii.get("thumburl") or ii.get("url"),
            "w": ii.get("width"), "h": ii.get("height"),
            "author": _plain(meta.get("Artist", {}).get("value")) or "unknown",
            "license": lic,
            "license_url": meta.get("LicenseUrl", {}).get("value"),
        })
        if len(out) >= n:
            break
    return out


def cmd_search(a):
    cdir = a.dir / "_candidates" / a.name
    if cdir.exists():
        shutil.rmtree(cdir)  # only this name's previous candidates (downloaded copies, not footage)
    cdir.mkdir(parents=True)
    found = search(a.query, a.n, a.width)
    if not found:
        sys.exit(f"error: no freely licensed results for {a.query!r} — try other words")
    tiles = []
    for k, c in enumerate(found, 1):
        ext = Path(urllib.parse.urlparse(c["url"]).path).suffix.lower() or ".jpg"
        f = cdir / f"{k}{ext}"
        try:
            f.write_bytes(_get(c["url"]))
        except Exception as e:  # one bad file shouldn't stop the search
            print(f"  skip {k}: {e}")
            time.sleep(1)
            continue
        c["file"] = f.name
        time.sleep(0.5)  # stay under Wikimedia's bot rate limit
        img = cv2.imread(str(f))
        if img is None:
            continue
        h, w = img.shape[:2]
        tw = 300
        th = int(h * tw / w)
        tile = cv2.resize(img, (tw, min(th, 420)) if th <= 420 else (tw, th))[:420]
        tiles.append(F.labeled(tile, top=f"{k}  {c['w']}×{c['h']}", bottom=c["license"][:30]))
        print(f"  {k}. {c['title'][:70]}  [{c['license']}] {c['author'][:40]}")
    (cdir / "candidates.json").write_text(json.dumps(found, ensure_ascii=False, indent=1))
    if not tiles:
        sys.exit(f"error: none of the {len(found)} candidates for {a.name} could be downloaded/read — retry or try other words")
    sheet = cdir / "sheet.jpg"
    cv2.imwrite(str(sheet), F.grid(tiles, cols=4))
    print(f"✓ {len(tiles)} candidates for {a.name} → {sheet}")


def cmd_pick(a):
    cdir = a.dir / "_candidates" / a.name
    cands = json.loads((cdir / "candidates.json").read_text())
    c = next((c for i, c in enumerate(cands, 1) if i == a.k and c.get("file")), None)
    if not c:
        sys.exit(f"error: no candidate {a.k} for {a.name}")
    src = cdir / c["file"]
    name = a.as_name or a.name
    dst = a.dir / f"{name}{src.suffix}"
    for old in a.dir.glob(f"{name}.*"):
        old.unlink()  # previous pick of this name (a downloaded copy)
    shutil.copy2(src, dst)
    cj = a.dir / "credits.json"
    credits = json.loads(cj.read_text()) if cj.exists() else {}
    credits[name] = {k: c[k] for k in ("title", "page", "author", "license", "license_url")} | {"file": dst.name}
    cj.write_text(json.dumps(credits, ensure_ascii=False, indent=1))
    print(f"✓ {name} ← {c['title']} [{c['license']}] → {dst}")


def cmd_credits(a):
    cj = a.dir / "credits.json"
    if not cj.exists():
        sys.exit(f"error: {cj} not found — pick images first")
    credits = json.loads(cj.read_text())
    for name, c in credits.items():
        print(f"{name}: {c['title']} — {c['author']}, {c['license']}  {c['page']}")
    print("\nCaption block:\nΕικόνες: " + " · ".join(f"{c['author']} ({c['license']})" for c in credits.values()) + " / Wikimedia Commons")
    print(f"✓ {len(credits)} credits")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("search")
    s.add_argument("name")
    s.add_argument("query")
    s.add_argument("--dir", type=Path, required=True)
    s.add_argument("--n", type=int, default=8)
    s.add_argument("--width", type=int, default=1600)
    k = sub.add_parser("pick")
    k.add_argument("name")
    k.add_argument("k", type=int)
    k.add_argument("--dir", type=Path, required=True)
    k.add_argument("--as", dest="as_name", help="save under another name (a second picture from the same search)")
    c = sub.add_parser("credits")
    c.add_argument("--dir", type=Path, required=True)
    a = p.parse_args()
    {"search": cmd_search, "pick": cmd_pick, "credits": cmd_credits}[a.cmd](a)


if __name__ == "__main__":
    main()
