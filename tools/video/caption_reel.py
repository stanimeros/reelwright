#!/usr/bin/env python3
"""
caption_reel.py — write a post caption for a finished reel with the agent CLI
(`claude -p`, Cursor agent as fallback — tools/video/_llm.py).

  tools/video/caption_reel.py <reel folder | video.mp4> [--ig <username>] [--write] [--note "focus on …"] [--lang el]

Reads what is SAID from the reel's own subtitles in src/ (subs/<CODE>.json of
the version's codes, in order — e.g. 20261019-v1-shifts → the "-v1-shifts"
entry of ReelVideo_20261019.jsx; classic clips: clip_subs.json); only when no
subtitles are found it transcribes the video (transcribe.py --fast). Plus the
client's voice: public/<client>/briefs/{profile,content-style}.md when they
exist, and the STYLE comes from real examples — with --ig, the account's last
12 reel captions straight from Instagram (the user's own words beat any rule),
else caption.txt files of the client's other reels. The agent copies their
length, casing, emoji and hashtag habits. Prints the caption; --write saves it
as caption.txt in the reel folder.
"""
import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _venv  # noqa: E402,F401
import _llm  # noqa: E402
from _paths import ROOT  # noqa: E402

HERE = Path(__file__).resolve().parent


def reel_video(path):
    p = Path(path).resolve()
    if p.is_file():
        return p.parent, p
    vids = sorted(f for f in p.glob("*.mp4") if not re.search(r"_(music|tiktok|nomusic|preview)$", f.stem)) or sorted(p.glob("*.mp4"))
    if not vids:
        sys.exit(f"Error: no mp4 in {p}")
    return p, vids[0]


def subtitles_text(client, name):
    """Spoken text of a reel from its subtitle files; '' if none found."""
    m = re.match(r"^(\d{8})(.*)$", name)
    if not m:
        return ""
    comp = ROOT / "src" / client / "compositions" / "reel" / m[1]
    if not comp.is_dir():
        return ""
    chunks = lambda f: " ".join(c.get("text", "") for c in json.loads(f.read_text(encoding="utf-8")))
    subs = comp / "subs"
    if m[2] and subs.is_dir():
        # the version's code list, e.g.  "-v1-shifts": { codes: ["AH1", …] }  or  "-organic": ["H7", …]
        for jsx in comp.glob("*.jsx"):
            hit = re.search(re.escape(json.dumps(m[2])) + r"\s*:\s*(?:\{[^}]*?codes:\s*)?\[([^\]]*)\]", jsx.read_text(encoding="utf-8"))
            if hit:
                codes = re.findall(r'"([^"]+)"', hit[1])
                files = []
                for c in codes:  # pair codes ("P1") play their a + b takes
                    files += [subs / f"{c}.json"] if (subs / f"{c}.json").exists() else sorted(subs.glob(f"{c}[ab].json"))
                if files:
                    return " ".join(chunks(f) for f in files)
    if (comp / "clip_subs.json").exists():
        return chunks(comp / "clip_subs.json")
    return " ".join(chunks(f) for f in sorted(subs.glob("*.json"))) if subs.is_dir() and not m[2] else ""


def ig_examples(username, n=12):
    """The account's last n reel captions (the user's own style), [] on any failure."""
    try:
        import ig_publish as ig
        tok = ig.load_env()
        uid, _ = ig.ig_user(tok, username)
        data = ig.call("GET", f"{uid}/media", tok, {"fields": "id,caption,media_product_type", "limit": 50}).get("data", [])
        # skip what this repo's tools posted — only the user's own hand-written captions set the style
        ours = {e.get("media_id") for e in (json.loads(ig.LOG.read_text()) if ig.LOG.exists() else [])}
        return [m["caption"].strip() for m in data if m.get("media_product_type") == "REELS" and m["id"] not in ours
                and (m.get("caption") or "").strip()][:n]
    except SystemExit:
        return []


def transcript(video):
    with tempfile.TemporaryDirectory() as d:
        out = Path(d) / "t.json"
        subprocess.run([sys.executable, str(HERE / "transcribe.py"), "--fast", str(video), "--out", str(out)],
                       capture_output=True, text=True)
        if not out.exists():
            return ""
        data = json.loads(out.read_text(encoding="utf-8"))
        return " ".join((v.get("text") or "") for v in data.values()).strip()


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("reel")
    p.add_argument("--write", action="store_true")
    p.add_argument("--note", default="", help="extra direction for this caption")
    p.add_argument("--ig", help="Instagram username whose recent reel captions set the style")
    p.add_argument("--lang", default="el")
    a = p.parse_args()

    folder, video = reel_video(a.reel)
    try:
        client = folder.relative_to(ROOT / "out").parts[0]
    except ValueError:
        client = folder.parent.parent.name
    briefs = ROOT / "public" / client / "briefs"
    voice = "\n\n".join(f.read_text(encoding="utf-8")[:3000] for f in (briefs / "profile.md", briefs / "content-style.md") if f.exists())
    examples = ig_examples(a.ig) if a.ig else []
    if not examples:
        examples = [f.read_text(encoding="utf-8").strip() for f in sorted(folder.parent.glob("*/caption.txt"))
                    if f.parent != folder][:4]
    said = subtitles_text(client, folder.name) or transcript(video)
    if not said and not examples:
        sys.exit("Error: nothing to go on (no speech found, no example captions)")

    lang = "Greek" if a.lang == "el" else a.lang
    parts = [
        f'Write ONE Instagram/TikTok caption for this short vertical reel by "{client}". Language: {lang}.',
        "Write it the way the examples below are written: same length, casing, punctuation, emoji habits, "
        "call-to-action style and hashtag habits (if they rarely use hashtags, use none or very few). "
        "Honest, no fluff, about what this video says. Without examples: one short sentence with one emoji.",
    ]
    if voice:
        parts.append("Brand notes:\n" + voice)
    if examples:
        parts.append("The account's own recent reel captions (match this style):\n---\n" + "\n---\n".join(examples) + "\n---")
    parts.append(f'What is said in the video: "{said}"')
    if a.note:
        parts.append("Extra direction: " + a.note)
    parts.append("Reply with the caption text only.")
    prompt = "\n\n".join(parts)
    cap = _llm.strip_fences(_llm.ask(prompt)).strip().strip('"')
    if a.write:
        (folder / "caption.txt").write_text(cap + "\n", encoding="utf-8")
    print(cap)
    print(f"✓ caption by {_llm.used()}" + (f" → {(folder / 'caption.txt').relative_to(ROOT)}" if a.write else ""), file=sys.stderr)


if __name__ == "__main__":
    main()
