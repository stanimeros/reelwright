#!/usr/bin/env python3
"""
cc0_music.py — find and fetch music that is free for commercial use with no
license to buy (CC0 / public domain) from Wikimedia Commons, for ads. Organic
IG/TikTok posts get their music in the app instead, so this is the only music
source the repo uses.

  tools/video/cc0_music.py search "chill hip hop" [--artist "Loyalty Freak Music"] [--limit 30]
  tools/video/cc0_music.py get "File:Loyalty Freak Music - 06 - People are spinning.ogg"
  tools/video/cc0_music.py library [--artist "Loyalty Freak Music" ...] [--max-per-artist 30]

Everything lands in the shared library public/library/music/ (all clients),
named <style>__<energy>__<bpm>bpm__<artist>-<title>.mp3, with index.json
(source + license per file) and index.md (table sorted style → energy → BPM).
Pick from the file name / index.md; use as staticFile("library/music/<file>").

search  prints CC0/PD audio files: license | duration | title | FMA genre tags.
        Good CC0 catalogues on Commons: "Loyalty Freak Music" (chill/jazz hip
        hop, lo-fi, disco/surf), "Komiku" (chiptune, lo-fi, soundtrack),
        "John Bartmann" (production music, ambient drones).
get     adds one file: re-checks the license (refuses anything not CC0 / public
        domain), downloads, measures style/energy/BPM, prints the drop /
        loudest-15 s (music_beats.py) so you can pick startAt.
library adds whole CC0 artist catalogues (style from the Free Music Archive
        genre tags; energy calm / easy / groovy / upbeat and BPM measured).
        Spooky/kids/Christmas tracks and anything < 40 s or > 6 min are skipped;
        re-runs only add new files (429 rate limits are retried with backoff).

Note the license in the composition's music comment too. Nothing here is
"royalty-free stock" — those need a paid license (see the video skill rules).
"""
import argparse
import json
import re
import subprocess
import sys
import urllib.parse
import time
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
API = "https://commons.wikimedia.org/w/api.php"
UA = "ai-remotion-studio/1.0 (cc0_music.py)"
OK_LICENSES = re.compile(r"^(cc0|cc-zero|public domain|pd\b|pdm)", re.I)


def api(**params):
    params.setdefault("format", "json")
    url = API + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def info(pages):
    for p in pages:
        ii = (p.get("imageinfo") or [{}])[0]
        meta = ii.get("extmetadata", {})
        lic = meta.get("LicenseShortName", {}).get("value", "")
        tags = [c["title"][9:].replace(" music from Free Music Archive", "")
                for c in p.get("categories", []) if "Free Music Archive" in c["title"]]
        yield {"title": p["title"], "license": lic, "dur": round(float(ii.get("duration", 0) or 0)),
               "url": (ii.get("url") or "").split("?")[0], "page": ii.get("descriptionurl", ""),
               "artist": re.sub("<[^>]+>", "", meta.get("Artist", {}).get("value", "")).strip(), "tags": tags}


def search(a):
    q = f"{a.query} {a.artist or ''} filetype:audio".strip()
    d = api(action="query", generator="search", gsrsearch=q, gsrnamespace=6, gsrlimit=min(a.limit * 3, 200),
            prop="imageinfo|categories", iiprop="url|extmetadata|size", cllimit="max")
    rows = [r for r in info(d.get("query", {}).get("pages", {}).values()) if OK_LICENSES.match(r["license"])]
    rows.sort(key=lambda r: r["title"])
    for r in rows[: a.limit]:
        print(f"{r['license']:<14} {r['dur']:>4}s  {r['title']}  [{', '.join(r['tags'][:4])}]")
    print(f"✓ {min(len(rows), a.limit)} CC0/PD file(s) — fetch one with: cc0_music.py get \"<title>\"",
          file=sys.stderr)


def slug(title):
    s = re.sub(r"^File:", "", title)
    s = re.sub(r"\.\w+$", "", s)
    s = re.sub(r"\s+-\s+\d+\s+-\s+", "_", s)  # "Artist - 06 - Name" → "Artist_Name"
    return re.sub(r"[^a-z0-9]+", "_", s.lower()).strip("_")


def get(a):
    title = a.title if a.title.startswith("File:") else f"File:{a.title}"
    d = api(action="query", titles=title, prop="imageinfo|categories", iiprop="url|extmetadata|size", cllimit="max")
    pages = list(d["query"]["pages"].values())
    if not pages or "missing" in pages[0]:
        sys.exit(f"error: {title} not found on Commons")
    r = next(info(pages))
    if not OK_LICENSES.match(r["license"]):
        sys.exit(f"error: {title} is '{r['license']}', not CC0/public domain — not usable in ads")
    index = load_index()
    fname = add_track(r, index)
    if not fname:
        sys.exit(1)
    write_md(index)
    print(f"✓ {r['license']} · {r['dur']}s → public/{LIB_REL}/{fname}   (staticFile path: \"{LIB_REL}/{fname}\")")
    beats = subprocess.run([sys.executable, str(Path(__file__).with_name("music_beats.py")), str(LIB / fname), "--json", "/dev/null"],
                           capture_output=True, text=True)
    print("  " + (beats.stderr.strip().splitlines() or ["(music_beats failed)"])[-1])


STYLE_RULES = [  # first match wins (FMA genre tags, lowercase)
    ("chillhop", ("hip hop beats", "lo-fi", "chill-out", "abstract hip hop", "alternative hip hop")),
    ("disco-funk", ("disco", "dance", "surf")),
    ("electronic", ("techno", "electropunk", "electronic", "synth-pop")),
    ("jazz", ("jazz",)),
    ("acoustic-folk", ("folk", "freak folk", "french")),
    ("cinematic", ("soundtrack", "contemporary classical", "instrumental")),
    ("ambient", ("ambient", "drone")),
    ("chiptune", ("chiptune",)),
]
SKIP_TAGS = ("halloween", "kid-friendly", "noise")
DEFAULT_ARTISTS = ["Loyalty Freak Music", "John Bartmann", "Komiku"]  # best ad fit first


def style_of(tags, title):
    t = [x.lower() for x in tags]
    for style, keys in STYLE_RULES:
        if any(k in x for x in t for k in keys):
            return style
    return "ambient" if "-master" in title else "production"


def energy_of(path):
    """calm / easy / groovy / upbeat from tempo × onset density (music_beats.py)."""
    r = subprocess.run([sys.executable, str(Path(__file__).with_name("music_beats.py")), str(path), "--json", "/dev/stdout"],
                       capture_output=True, text=True)
    try:
        d = json.loads(r.stdout[: r.stdout.rindex("}") + 1])
    except ValueError:
        return None, "easy"
    bpm = d["bpm"]
    secs = d["beats"][-1] - d["beats"][0] if len(d["beats"]) > 1 else 1
    beat_rate = len(d["beats"]) / max(secs, 1)  # regular, strong beats → groove
    bpm_eff = bpm if bpm < 140 else bpm / 2  # count half-time feel
    if bpm_eff < 80 or beat_rate < 1.0:
        e = "calm"
    elif bpm_eff < 95:
        e = "easy"
    elif bpm_eff < 118:
        e = "groovy"
    else:
        e = "upbeat"
    return round(bpm_eff), e


LIB_REL = "library/music"
LIB = ROOT / "public" / LIB_REL
IDX = LIB / "index.json"


def load_index():
    LIB.mkdir(parents=True, exist_ok=True)
    return json.loads(IDX.read_text(encoding="utf-8")) if IDX.exists() else {}


def download(url, dest, tries=4):
    """GET with backoff — Commons answers 429 when fetching many files."""
    for k in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=120) as resp, open(dest, "wb") as f:
                f.write(resp.read())
            return True
        except urllib.error.HTTPError as e:
            if e.code != 429 or k == tries - 1:
                raise
            time.sleep(10 * (k + 1))
    return False


def add_track(r, index):
    """Download one Commons file into the library, named <style>__<energy>__<bpm>bpm__<artist-title>.mp3."""
    name = re.sub(r"\s+-\s+\d+\s+-\s+", " - ", r["title"][5:]).rsplit(".", 1)[0]
    tmp = LIB / ".download"
    try:
        download(r["url"], tmp)
    except OSError as e:
        print(f"  ✗ {name}: {e}", file=sys.stderr)
        return None
    style = style_of(r["tags"], r["title"])
    bpm, energy = energy_of(tmp)
    artist, _, title = name.partition(" - ")
    fname = f"{style}__{energy}__{bpm or 0:03d}bpm__{re.sub(r'[^a-z0-9]+', '-', (artist + ' ' + title).lower()).strip('-')}.mp3"
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(tmp), "-vn", "-c:a", "libmp3lame", "-q:a", "3",
                    str(LIB / fname)], check=True)
    tmp.unlink()
    index[fname] = {"title": r["title"], "artist": artist or r["artist"], "name": title or name, "style": style,
                    "energy": energy, "bpm": bpm, "dur": r["dur"], "tags": r["tags"], "license": r["license"],
                    "source": r["page"], "fetched": date.today().isoformat()}
    IDX.write_text(json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"  + {fname}", file=sys.stderr)
    return fname


def library(a):
    index = load_index()
    added = sum(fetch_artist(artist, a.max_per_artist, index) for artist in a.artist or DEFAULT_ARTISTS)
    write_md(index)
    print(f"✓ {added} added, {len(index)} in public/{LIB_REL}/ (index.md)")


def fetch_artist(artist, cap, index):
    have = {v["title"] for v in index.values()}
    rows, cont = [], {}
    while True:
        d = api(action="query", generator="search", gsrsearch=f'"{artist}" filetype:audio', gsrnamespace=6,
                gsrlimit=50, prop="imageinfo|categories", iiprop="url|extmetadata|size", cllimit="max", **cont)
        rows += [r for r in info(d.get("query", {}).get("pages", {}).values())
                 if OK_LICENSES.match(r["license"]) and r["title"].startswith(f"File:{artist}")]
        if "continue" not in d or len(rows) > 600:
            break
        cont = d["continue"]
    seen, added = set(), 0
    for r in sorted(rows, key=lambda r: r["title"]):
        name = re.sub(r"\s+-\s+\d+\s+-\s+", " - ", r["title"][5:]).rsplit(".", 1)[0]
        if r["title"] in have or name in seen or not 40 <= r["dur"] <= 360:
            continue
        if any(t.lower().startswith(SKIP_TAGS) for t in r["tags"]) or re.search(
                r"christmas|santa|deck the|tannenbaum|rudolph|auld lang|joy to the|drummer boy", name, re.I):
            continue
        seen.add(name)
        if added >= cap:
            break
        if add_track(r, index):
            added += 1
    return added


def write_md(index):
    order = {"calm": 0, "easy": 1, "groovy": 2, "upbeat": 3}
    md = ["# CC0 music library (free for commercial use, no attribution)", "",
          "For Meta ads (organic posts get music in the app). Pick by style → energy → BPM; "
          "`staticFile(\"library/music/<file>\")`. Start offset: `music_beats.py <file>` (drops / loudest).", "",
          "| file | style | energy | BPM | length | source |", "|---|---|---|---|---|---|"]
    for f, v in sorted(index.items(), key=lambda kv: (kv[1]["style"], order.get(kv[1]["energy"], 9), kv[1]["bpm"] or 0)):
        md.append(f"| `{f}` | {v['style']} | {v['energy']} | {v['bpm']} | {v['dur'] // 60}:{v['dur'] % 60:02d} | "
                  f"[{v['artist']} – {v['name']}]({v['source']}) |")
    (LIB / "index.md").write_text("\n".join(md) + "\n", encoding="utf-8")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("search", help="list CC0/PD audio on Commons")
    s.add_argument("query")
    s.add_argument("--artist")
    s.add_argument("--limit", type=int, default=30)
    g = sub.add_parser("get", help="add one Commons file to the shared library")
    g.add_argument("title", help='Commons file title, e.g. "File:Loyalty Freak Music - 08 - Beach.ogg"')
    lb = sub.add_parser("library", help="build/extend the shared CC0 library in public/library/music/")
    lb.add_argument("--artist", action="append", help=f"artist to include (default: {', '.join(DEFAULT_ARTISTS)})")
    lb.add_argument("--max-per-artist", type=int, default=30, help="max new tracks per artist this run")
    a = p.parse_args()
    {"search": search, "get": get, "library": library}[a.cmd](a)


if __name__ == "__main__":
    main()
