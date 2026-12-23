#!/usr/bin/env python3
"""
gen_images.py — generate a reel's pictures with the OpenAI Images API, all in ONE shared style, as small JPGs.

  tools/video/gen_images.py --prompts <clip>/images/prompts.json --dir <clip>/images [--only a,b] [--force]
                            [--model gpt-image-2.6-flare] [--quality low] [--width 900] [--jobs 4] [--dry-run]

prompts.json:
  { "style": "a 19th-century oil painting in the manner of the old masters, muted earthy colors, …",
    "images": { "socrates": {"prompt": "Socrates in a white robe teaching young men in an Athenian portico"},
                "servers":  {"prompt": "…", "aspect": "portrait", "style": "a 1950s black-and-white archival photo, …"} } }
  aspect: landscape (default, 1024×688 ≈ 3:2) | portrait (688×1024) | square (848×848) — the smallest the API makes
  (≈ 0.7 MP; a reel card is ≤ 860×600, so nothing bigger is needed). "style" per image overrides
  the shared one (mix paintings and vintage photos like the @foolish.liam reference, but write each style once).

→ <dir>/<name>.jpg (scaled to --width px wide: the card is ≤ 860 px, no need for more), <dir>/generated.json
  (prompt, style, model, size per name — the record of what made each picture) and <dir>/generated_sheet.jpg
  (every picture, labeled: open it and re-roll the weak ones with --only name --force).
Idempotent: existing <name>.jpg are skipped unless --force. Requests run --jobs at a time.
API key: OPENAI_API_KEY from the environment or the repo's .env (gitignored).
Cheap by default: --quality low at the minimum size = ~500 output tokens a picture (~6 s); low already looks like a real
painting / archival photo on a reel card. List the models a key has: GET /v1/models (ids with "image").
"""
import argparse
import base64
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _venv  # noqa: E402,F401
import cv2  # noqa: E402

import _frames as F  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
SIZES = {"landscape": "1024x688", "portrait": "688x1024", "square": "848x848"}  # the API's minimum pixel budget (~0.7 MP): smaller is refused


def api_key():
    key = os.environ.get("OPENAI_API_KEY")
    env = ROOT / ".env"
    if not key and env.exists():
        for line in env.read_text().splitlines():
            m = re.match(r"\s*(?:export\s+)?OPENAI_API_KEY\s*=\s*(.*)$", line)
            if m:
                key = m.group(1).strip().strip("'\"")
    if not key:
        sys.exit("✗ OPENAI_API_KEY not set (environment or .env in the repo root)")
    return key


def generate(key, model, prompt, size, quality):
    body = json.dumps({"model": model, "prompt": prompt, "size": size, "quality": quality, "n": 1}).encode()
    for attempt in range(5):
        req = urllib.request.Request("https://api.openai.com/v1/images/generations", data=body,
                                     headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                d = json.load(r)["data"][0]
            if d.get("b64_json"):
                return base64.b64decode(d["b64_json"])
            with urllib.request.urlopen(d["url"], timeout=120) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            msg = e.read().decode(errors="replace")[:400]
            if e.code in (429, 500, 502, 503) and attempt < 4:
                time.sleep(10 * (attempt + 1))
                continue
            raise RuntimeError(f"HTTP {e.code}: {msg}") from None
    raise RuntimeError("gave up after retries")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--prompts", type=Path, required=True)
    ap.add_argument("--dir", type=Path, required=True)
    ap.add_argument("--only", help="comma-separated names")
    ap.add_argument("--force", action="store_true", help="re-generate existing pictures")
    ap.add_argument("--model", default="gpt-image-2.6-flare")
    ap.add_argument("--quality", default="low", choices=["low", "medium", "high", "auto"])
    ap.add_argument("--width", type=int, default=900)
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--dry-run", action="store_true", help="print the full prompts, call nothing")
    a = ap.parse_args()
    spec = json.loads(a.prompts.read_text(encoding="utf-8"))
    style = spec.get("style", "")
    items = spec["images"]
    only = set(a.only.split(",")) if a.only else None
    todo = [(n, it) for n, it in items.items() if (not only or n in only) and (a.force or not (a.dir / f"{n}.jpg").exists())]
    if only and (missing := only - set(items)):
        sys.exit(f"✗ not in {a.prompts.name}: {', '.join(sorted(missing))}")
    full = lambda it: f"{it['prompt']}. {it.get('style', style)}".strip()  # noqa: E731
    if a.dry_run:
        for n, it in todo:
            print(f"{n} [{it.get('aspect', 'landscape')}]: {full(it)}")
        print(f"✓ {len(todo)} to generate (dry run)")
        return
    a.dir.mkdir(parents=True, exist_ok=True)
    key = api_key()
    log_path = a.dir / "generated.json"
    log = json.loads(log_path.read_text(encoding="utf-8")) if log_path.exists() else {}

    def one(job):
        n, it = job
        size = SIZES[it.get("aspect", "landscape")]
        try:
            raw = generate(key, a.model, full(it), size, a.quality)
        except Exception as e:
            return n, None, str(e)
        tmp = a.dir / f".{n}.png"
        tmp.write_bytes(raw)
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(tmp), "-vf", f"scale={a.width}:-2", "-q:v", "3",
                        str(a.dir / f"{n}.jpg")], check=True)
        tmp.unlink()
        return n, {"prompt": it["prompt"], "style": it.get("style", style), "model": a.model, "size": size, "quality": a.quality}, None

    failed = []
    with ThreadPoolExecutor(max_workers=a.jobs) as ex:
        for n, rec, err in ex.map(one, todo):
            if err:
                failed.append(n)
                print(f"  ✗ {n}: {err}")
            else:
                log[n] = rec
                print(f"  ✓ {n}")
    log_path.write_text(json.dumps(log, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    tiles = []
    for n in items:
        img = cv2.imread(str(a.dir / f"{n}.jpg"))
        if img is not None:
            h, w = img.shape[:2]
            tiles.append(F.labeled(cv2.resize(img, (300, int(h * 300 / w)))[:450], top=n))
    if tiles:
        cv2.imwrite(str(a.dir / "generated_sheet.jpg"), F.grid(tiles, cols=5))
    print(f"✓ {len(todo) - len(failed)} generated, {len(failed)} failed → {a.dir}" + (f"  sheet {a.dir / 'generated_sheet.jpg'}" if tiles else ""))
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
