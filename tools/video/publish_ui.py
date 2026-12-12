#!/usr/bin/env python3
"""
publish_ui.py — local publishing app for finished reels: pick a reel from out/,
preview it, write/generate the caption (agent CLI), pick Instagram or TikTok
and the account, set the post options and publish. A thin UI over the repo's
CLI tools — it runs ig_publish.py / tiktok_publish.py / caption_reel.py.

  tools/video/publish_ui.py [--port 8765] [--no-open]
      → http://127.0.0.1:8765 (the same host:port as TikTok's Desktop redirect
        URI, so "Connect TikTok" finishes inside the app at /callback/)

Instagram: account, trial (manual / auto) or normal reel, optional Instagram
music at the default track (≤ 8, off by default), feed on/off — uploads <name>.mp4.
TikTok (TikTok's posting-UX rules): creator nickname/avatar shown, privacy
chosen by the user (no default), comment/duet/stitch toggles (greyed when the
creator disabled them), commercial-content disclosure, the Music Usage
Confirmation consent; Direct post (needs TikTok's app audit on a public
account) or Draft — uploads <name>_tiktok.mp4 if there is one, else <name>.mp4.
Only listens on 127.0.0.1. Publishing still goes through the tools' own
--yes, triggered only by the Publish button.
"""
import argparse
import json
import mimetypes
import re
import subprocess
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _venv  # noqa: E402,F401
from _paths import ROOT  # noqa: E402

HERE = Path(__file__).resolve().parent
OUT = ROOT / "out"
PAGE = HERE / "publish_ui.html"
PY = sys.executable


def tool(name, *args, timeout=1800):
    r = subprocess.run([PY, str(HERE / name), *args], capture_output=True, text=True, cwd=ROOT, timeout=timeout)
    return r.returncode, (r.stdout + ("\n" + r.stderr if r.stderr.strip() else "")).strip()


def reels():
    items = []
    for d in sorted(OUT.glob("*/reel/*/"), key=lambda p: p.name, reverse=True):
        vids = sorted(d.glob("*.mp4"))
        if not vids:
            continue
        plain = next((v for v in vids if not re.search(r"_(music|tiktok|nomusic|preview)$", v.stem)), vids[0])
        tiktok = next((v for v in vids if v.stem.endswith("_tiktok")), None)
        cap = d / "caption.txt"
        pub = json.loads((d / "published.json").read_text()) if (d / "published.json").exists() else []
        items.append({
            "id": str(d.relative_to(OUT)), "name": d.name, "client": d.parts[-3],
            "plain": str(plain.relative_to(OUT)), "tiktok": str(tiktok.relative_to(OUT)) if tiktok else None,
            "caption": cap.read_text(encoding="utf-8").strip() if cap.exists() else "",
            "published": [{"platform": e.get("platform", "instagram"), "trial": e.get("trial"),
                           "link": e.get("permalink"), "when": e.get("published")} for e in pub],
        })
    return items


def accounts():
    res = {"instagram": {"ok": False}, "tiktok": {"ok": False}}
    try:
        import ig_publish as ig
        tok = ig.load_env()
        res["instagram"] = {"ok": True, "accounts": [{"username": acc.get("username"), "id": acc["id"], "followers": acc.get("followers_count"),
                                                      "page": page} for page, acc in ig.ig_accounts(tok)]}
    except SystemExit as e:
        res["instagram"] = {"ok": False, "error": str(e)}
    try:
        import tiktok_publish as tt
        res["tiktok"] = {"ok": True, "creator": tt.creator_info()}
    except SystemExit as e:
        res["tiktok"] = {"ok": False, "error": str(e), "login": "not logged in" in str(e) or "token" in str(e).lower()}
    return res


def publish(body):
    folder = OUT / body["id"]
    if not folder.resolve().is_relative_to(OUT.resolve()) or not folder.is_dir():
        return {"ok": False, "output": "unknown reel"}
    if "caption" in body:
        (folder / "caption.txt").write_text(body["caption"].strip() + "\n", encoding="utf-8")
    if body["platform"] == "instagram":
        r = next(x for x in reels() if x["id"] == body["id"])
        args = ["--ig", body["account"], "publish", str(OUT / r["plain"]), "--yes"]
        if body.get("music", False):
            args += ["--audio-id", "default"]
        if body.get("trial") in ("manual", "auto"):
            args += ["--trial", body["trial"]]
        elif body.get("no_feed"):
            args.append("--no-feed")
        code, out = tool("ig_publish.py", *args)
    else:
        mode = body.get("mode", "draft")
        args = [mode, str(folder), "--yes"]
        if mode == "direct":
            args += ["--privacy", body["privacy"]]
            for k in ("no_comments", "no_duet", "no_stitch", "brand_organic", "brand_content"):
                if body.get(k):
                    args.append("--" + k.replace("_", "-"))
        code, out = tool("tiktok_publish.py", *args)
    link = re.search(r"https://www\.instagram\.com/\S+", out)
    return {"ok": code == 0, "output": out, "link": link.group(0) if link else None}


class H(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def send(self, code, body, ctype="application/json"):
        data = body if isinstance(body, bytes) else (json.dumps(body, ensure_ascii=False).encode() if ctype == "application/json" else body.encode())
        self.send_response(code)
        self.send_header("Content-Type", ctype + ("; charset=utf-8" if ctype.startswith(("text", "application/json")) else ""))
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}")

    def media(self, rel):
        f = (OUT / rel).resolve()
        if not f.is_relative_to(OUT.resolve()) or not f.is_file():
            return self.send(404, {"error": "not found"})
        size = f.stat().st_size
        rng = re.match(r"bytes=(\d+)-(\d*)", self.headers.get("Range", ""))
        start, end = (int(rng[1]), int(rng[2]) if rng[2] else size - 1) if rng else (0, size - 1)
        end = min(end, start + 4 * 1024 * 1024 - 1, size - 1)  # ≤ 4 MB per range answer
        with open(f, "rb") as fh:
            fh.seek(start)
            data = fh.read(end - start + 1)
        self.send_response(206 if rng else 200)
        self.send_header("Content-Type", mimetypes.guess_type(f.name)[0] or "application/octet-stream")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(len(data)))
        if rng:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        u = urlparse(self.path)
        if u.path == "/":
            return self.send(200, PAGE.read_text(encoding="utf-8"), "text/html")
        if u.path.startswith("/media/"):
            return self.media(u.path[len("/media/"):])
        if u.path == "/api/reels":
            return self.send(200, reels())
        if u.path == "/api/accounts":
            return self.send(200, accounts())
        if u.path == "/api/tiktok/login":
            import tiktok_publish as tt
            url, _ = tt.cmd_auth_url(argparse.Namespace())
            return self.send(200, {"url": url})
        if u.path.startswith("/callback"):
            import tiktok_publish as tt
            full = f"http://{self.headers.get('Host')}{self.path}"
            try:
                tt.cmd_login(argparse.Namespace(url=full))
                msg = "TikTok connected"
            except SystemExit as e:
                msg = f"TikTok login failed: {e}"
            self.send_response(302)
            self.send_header("Location", "/?msg=" + re.sub(r"[^\w .:-]", "", msg)[:200].replace(" ", "%20"))
            return self.end_headers()
        return self.send(404, {"error": "not found"})

    def do_POST(self):
        u = urlparse(self.path)
        b = self.body()
        if u.path == "/api/caption":
            folder = OUT / b["id"]
            (folder / "caption.txt").write_text(b["caption"].strip() + "\n", encoding="utf-8")
            return self.send(200, {"ok": True})
        if u.path == "/api/caption/generate":
            args = [str(OUT / b["id"])] + (["--note", b["note"]] if b.get("note") else []) + (["--ig", b["ig"]] if b.get("ig") else [])
            code, out = tool("caption_reel.py", *args, timeout=300)
            text = "\n".join(l for l in out.splitlines() if not l.startswith("✓"))
            return self.send(200, {"ok": code == 0, "caption": text.strip() if code == 0 else "", "error": "" if code == 0 else out})
        if u.path == "/api/publish":
            return self.send(200, publish(b))
        return self.send(404, {"error": "not found"})


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--no-open", action="store_true")
    a = p.parse_args()
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), H)
    url = f"http://127.0.0.1:{a.port}/"
    print(f"✓ Publisher on {url}  (Ctrl+C to stop)", flush=True)
    if not a.no_open:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
