#!/usr/bin/env python3
"""
tiktok_publish.py — post finished reels to TikTok (Content Posting API):
  direct  publishes with the caption (caption.txt). Needs TikTok's app AUDIT for
          a public TikTok account: an unaudited app can only post to accounts
          that are themselves private (error unaudited_client_can_only_post_to_
          private_accounts — whatever --privacy says; found 2026-10-20 on
          @stanimeros_dev). Until then use draft. --privacy auto takes the most
          public level TikTok offers this account (creator_info).
  draft   sends it to the app's inbox/drafts; TikTok's video drafts take NO
          caption (only photo drafts do) — --copy-caption puts it on the clipboard.
Video: pass the reel folder (or any mp4); a folder means <name>_tiktok.mp4 —
the render.py --both file with the quiet CC0 bed (TikTok's own sounds can't be
attached through the API).

  tools/video/tiktok_publish.py login
      opens the TikTok login in the browser and catches the answer on the local
      redirect URI (a Desktop app must use 127.0.0.1/localhost) → tokens in
      .auth/tiktok.json (gitignored; access token 24 h, auto-refreshed; refresh
      token 365 days). `login "<url>"` finishes by hand if the page didn't load.
  tools/video/tiktok_publish.py whoami
  tools/video/tiktok_publish.py direct <reel folder|video.mp4> [--privacy auto|public|followers|friends|self]
      [--no-comments] [--no-duet] [--no-stitch] [--cover-ms 1500] [--yes]
  tools/video/tiktok_publish.py draft <reel folder|video.mp4> [--copy-caption] [--yes]
      Without --yes both only print what they would send.
  tools/video/tiktok_publish.py status <publish_id>
  tools/video/tiktok_publish.py creator      TikTok creator_info (JSON) for a posting UI

Config: TIKTOK_CLIENT_KEY, TIKTOK_CLIENT_SECRET (+ optional TIKTOK_REDIRECT_URI,
default http://127.0.0.1:8765/callback/ — must match the app's Login Kit redirect URI)
from the environment or the repo .env. App scopes: user.info.basic, video.upload,
video.publish (log in again after adding a scope).
In Sandbox mode, add your TikTok account as a target user.
Log: each post appends {platform: "tiktok-direct"|"tiktok-draft", publish_id, …} to
out/social/published.json and the reel folder's published.json.
"""
import argparse
import hashlib
import json
import os
import re
import secrets
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _venv  # noqa: E402,F401
from _paths import ROOT  # noqa: E402

API = "https://open.tiktokapis.com/v2"
AUTH = ROOT / ".auth" / "tiktok.json"
LOG = ROOT / "out" / "social" / "published.json"
SCOPES = "user.info.basic,video.upload,video.publish"


def env():
    f = ROOT / ".env"
    if f.exists():
        for ln in f.read_text(encoding="utf-8").splitlines():
            m = re.match(r"^\s*([A-Z_][A-Z0-9_]*)\s*=\s*(.*)$", ln)
            if m and not os.environ.get(m[1]):
                os.environ[m[1]] = m[2].strip().strip("'\"")
    for k in ("TIKTOK_CLIENT_KEY", "TIKTOK_CLIENT_SECRET"):
        if not os.environ.get(k):
            sys.exit(f"Error: {k} missing (repo .env) — from developers.tiktok.com → your app → App details")
    return os.environ["TIKTOK_CLIENT_KEY"], os.environ["TIKTOK_CLIENT_SECRET"], os.environ.get("TIKTOK_REDIRECT_URI", "http://127.0.0.1:8765/callback/")


def http(method, url, data=None, headers=None, form=False):
    body = None
    if data is not None:
        body = urllib.parse.urlencode(data).encode() if form else (data if isinstance(data, bytes) else json.dumps(data).encode())
    req = urllib.request.Request(url, data=body, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=600) as r:
            raw = r.read()
            return json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as e:
        raise SystemExit(f"Error: {method} {url.split('?')[0]}: {e.code} {e.read().decode(errors='replace')[:400]}")


def save_tokens(t):
    t["obtained"] = time.time()
    AUTH.parent.mkdir(exist_ok=True)
    AUTH.write_text(json.dumps(t, indent=1))
    AUTH.chmod(0o600)


def token():
    key, secret, _ = env()
    if not AUTH.exists():
        sys.exit("Error: not logged in — run auth-url, then login")
    t = json.loads(AUTH.read_text())
    if time.time() > t["obtained"] + t.get("expires_in", 86400) - 300:
        r = http("POST", f"{API}/oauth/token/", {"client_key": key, "client_secret": secret, "grant_type": "refresh_token",
                                                  "refresh_token": t["refresh_token"]}, {"Content-Type": "application/x-www-form-urlencoded"}, form=True)
        if "access_token" not in r:
            sys.exit(f"Error: token refresh failed ({r.get('error_description') or r}) — log in again")
        save_tokens(r)
        t = r
    return t["access_token"]


def cmd_auth_url(a):
    key, _, redirect = env()
    verifier = "".join(secrets.choice("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~") for _ in range(64))
    state = secrets.token_urlsafe(12)
    # TikTok's desktop PKCE: hex SHA-256 of the verifier (not the RFC 7636 base64url form)
    challenge = hashlib.sha256(verifier.encode()).hexdigest()
    AUTH.parent.mkdir(exist_ok=True)
    (AUTH.parent / "tiktok_pkce.json").write_text(json.dumps({"verifier": verifier, "state": state}))
    q = {"client_key": key, "scope": SCOPES, "response_type": "code", "redirect_uri": redirect, "state": state,
         "code_challenge": challenge, "code_challenge_method": "S256"}
    url = "https://www.tiktok.com/v2/auth/authorize/?" + urllib.parse.urlencode(q)
    print(url)
    return url, redirect


def catch_redirect(redirect, timeout=300):
    """Serve the local redirect URI once and return the full URL TikTok sent the browser to."""
    from http.server import BaseHTTPRequestHandler, HTTPServer
    u = urllib.parse.urlparse(redirect)
    got = {}

    class H(BaseHTTPRequestHandler):
        def do_GET(self):
            got["url"] = f"{u.scheme}://{u.netloc}{self.path}"
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write("<h2>TikTok connected — you can close this tab.</h2>".encode())

        def log_message(self, *_):
            pass

    srv = HTTPServer((u.hostname, u.port or 80), H)
    srv.timeout = timeout
    while "url" not in got or "code=" not in got["url"] and "error=" not in got["url"]:
        srv.handle_request()
        if "url" not in got:
            sys.exit("Error: no answer from TikTok within 5 min — run login again")
    srv.server_close()
    return got["url"]


def cmd_login(a):
    key, secret, redirect = env()
    if not a.url:
        url, redirect = cmd_auth_url(a)
        subprocess.run(["open", url])
        print("→ approve in the browser; waiting for TikTok…")
        a.url = catch_redirect(redirect)
    q = urllib.parse.parse_qs(urllib.parse.urlparse(a.url).query) if "://" in a.url else {"code": [a.url]}
    if "error" in q:
        sys.exit(f"Error: TikTok said {q['error'][0]}: {q.get('error_description', [''])[0]}")
    pk = json.loads((AUTH.parent / "tiktok_pkce.json").read_text()) if (AUTH.parent / "tiktok_pkce.json").exists() else {}
    if pk.get("state") and q.get("state", [pk["state"]])[0] != pk["state"]:
        sys.exit("Error: state mismatch — run auth-url again and use that link")
    data = {"client_key": key, "client_secret": secret, "code": q["code"][0], "grant_type": "authorization_code", "redirect_uri": redirect}
    if pk.get("verifier"):
        data["code_verifier"] = pk["verifier"]
    r = http("POST", f"{API}/oauth/token/", data, {"Content-Type": "application/x-www-form-urlencoded"}, form=True)
    if "access_token" not in r:
        sys.exit(f"Error: login failed ({r.get('error_description') or r})")
    save_tokens(r)
    (AUTH.parent / "tiktok_pkce.json").unlink(missing_ok=True)
    print(f"✓ logged in (scopes: {r.get('scope')}) — tokens in {AUTH.relative_to(ROOT)}")
    cmd_whoami(a)


def cmd_whoami(a):
    r = http("GET", f"{API}/user/info/?fields=open_id,display_name", headers={"Authorization": f"Bearer {token()}"})
    u = r.get("data", {}).get("user", {})
    print(f"✓ TikTok: {u.get('display_name')} (open_id {u.get('open_id', '?')[:8]}…)")


PRIVACY = {"public": "PUBLIC_TO_EVERYONE", "followers": "FOLLOWER_OF_CREATOR", "friends": "MUTUAL_FOLLOW_FRIENDS", "self": "SELF_ONLY"}


def resolve_video(path):
    p = Path(path).resolve()
    if p.is_dir():
        hits = sorted(p.glob("*_tiktok.mp4")) or sorted(f for f in p.glob("*.mp4") if not re.search(r"_(music|nomusic|tiktok)$", f.stem))
        if not hits:
            sys.exit(f"Error: no <name>_tiktok.mp4 in {p} — export with render.py --both")
        p = hits[0]
    if not p.exists():
        sys.exit(f"Error: {p} not found")
    return p


def send_file(tok, endpoint, body, video):
    """init (FILE_UPLOAD) → PUT the bytes → poll status; returns (publish_id, status dict)."""
    size = video.stat().st_size
    # one chunk up to 64 MB (TikTok: chunks 5–64 MB, a smaller file is a single chunk)
    chunk = size if size <= 64 * 1024 * 1024 else 10 * 1024 * 1024
    count = max(1, size // chunk)
    body = {**body, "source_info": {"source": "FILE_UPLOAD", "video_size": size, "chunk_size": chunk, "total_chunk_count": count}}
    init = http("POST", f"{API}/post/publish/{endpoint}/", body,
                {"Authorization": f"Bearer {tok}", "Content-Type": "application/json; charset=UTF-8"})
    if init.get("error", {}).get("code", "ok") != "ok":
        sys.exit(f"Error: init failed: {init['error']}")
    pid, url = init["data"]["publish_id"], init["data"]["upload_url"]
    data = video.read_bytes()
    for i in range(count):
        start = i * chunk
        end = size - 1 if i == count - 1 else start + chunk - 1  # the last chunk takes the remainder
        part = data[start:end + 1]
        http("PUT", url, part, {"Content-Type": "video/mp4", "Content-Length": str(len(part)), "Content-Range": f"bytes {start}-{end}/{size}"})
    st = {}
    for _ in range(60):
        st = http("POST", f"{API}/post/publish/status/fetch/", {"publish_id": pid},
                  {"Authorization": f"Bearer {tok}", "Content-Type": "application/json; charset=UTF-8"}).get("data", {})
        if st.get("status") in ("SEND_TO_USER_INBOX", "PUBLISH_COMPLETE", "FAILED"):
            break
        time.sleep(5)
    if st.get("status") == "FAILED":
        sys.exit(f"Error: TikTok failed it: {st.get('fail_reason')}")
    return pid, st


def log_post(entry, video):
    entry = {**entry, "video": str(video.relative_to(ROOT) if video.is_relative_to(ROOT) else video),
             "published": datetime.now(timezone.utc).isoformat()}
    for f in (LOG, video.parent / "published.json"):
        f.parent.mkdir(parents=True, exist_ok=True)
        log = json.loads(f.read_text()) if f.exists() else []
        f.write_text(json.dumps(log + [entry], ensure_ascii=False, indent=1))


def caption_of(video):
    cap = video.parent / "caption.txt"
    return cap.read_text(encoding="utf-8").strip() if cap.exists() else ""


def cmd_draft(a):
    video = resolve_video(a.video)
    caption = caption_of(video)
    print(f"→ TikTok drafts  {video.name}  ({video.stat().st_size / 1e6:.1f} MB)")
    if caption:
        print("  caption (paste in the app — video drafts take none): " + caption.replace("\n", "\n    "))
    if not a.yes:
        print("(not sent — add --yes)")
        return
    pid, st = send_file(token(), "inbox/video/init", {}, video)
    log_post({"platform": "tiktok-draft", "publish_id": pid, "status": st.get("status")}, video)
    if a.copy_caption and caption:
        subprocess.run(["pbcopy"], input=caption.encode())
        print("  caption copied to the clipboard")
    print(f"✓ in your TikTok drafts/inbox ({st.get('status') or 'processing'}) — open TikTok, paste the caption, post  [{pid}]")


def creator_info(tok=None):
    """TikTok's creator_info: nickname, avatar, privacy_level_options, comment/duet/stitch
    disabled flags, max_video_post_duration_sec (needs video.publish)."""
    return http("POST", f"{API}/post/publish/creator_info/query/", {},
                {"Authorization": f"Bearer {tok or token()}", "Content-Type": "application/json; charset=UTF-8"}).get("data", {})


def cmd_creator(a):
    print(json.dumps(creator_info(), ensure_ascii=False, indent=1))


def cmd_direct(a):
    video = resolve_video(a.video)
    caption = caption_of(video)
    if not re.search(r"_tiktok$", video.stem):
        print("  note: not a _tiktok file — it may have no music (render.py --both makes <name>_tiktok.mp4)")
    tok = token()
    info = creator_info(tok)
    options = info.get("privacy_level_options") or ["SELF_ONLY"]
    want = [PRIVACY[a.privacy]] if a.privacy != "auto" else ["PUBLIC_TO_EVERYONE", "FOLLOWER_OF_CREATOR", "MUTUAL_FOLLOW_FRIENDS", "SELF_ONLY"]
    privacy = next((p for p in want if p in options), None)
    if not privacy:
        sys.exit(f"Error: TikTok doesn't offer {want[0]} for this account (allowed: {', '.join(options)})")
    post_info = {"title": caption, "privacy_level": privacy, "disable_comment": a.no_comments or bool(info.get("comment_disabled")),
                 "disable_duet": a.no_duet or bool(info.get("duet_disabled")), "disable_stitch": a.no_stitch or bool(info.get("stitch_disabled"))}
    if a.cover_ms is not None:
        post_info["video_cover_timestamp_ms"] = a.cover_ms
    if a.brand_organic:  # commercial content disclosure: promoting your own business
        post_info["brand_organic_toggle"] = True
    if a.brand_content:  # paid partnership / branded content (not allowed with SELF_ONLY)
        post_info["brand_content_toggle"] = True
    print(f"→ TikTok @{info.get('creator_username', '?')}  {video.name}  ({video.stat().st_size / 1e6:.1f} MB)")
    print(f"  privacy {privacy}" + ("  (TikTok allows only private until the app is audited — make it public in the app: ⋯ → Privacy → Everyone)" if privacy == "SELF_ONLY" else ""))
    print("  caption: " + (caption.replace("\n", "\n           ") if caption else "(none — no caption.txt)"))
    if not a.yes:
        print("(not posted — add --yes)")
        return
    try:
        pid, st = send_file(tok, "video/init", {"post_info": post_info}, video)
    except SystemExit as e:
        if "unaudited_client_can_only_post_to_private_accounts" in str(e):
            sys.exit("Error: TikTok blocks direct posts from an unaudited app to a public account (any privacy level). "
                     "Use `draft` until the app passes TikTok's audit (developers.tiktok.com → submit for review).")
        raise
    log_post({"platform": "tiktok-direct", "publish_id": pid, "status": st.get("status"), "privacy": privacy,
              "post_ids": st.get("publicaly_available_post_id") or st.get("publicly_available_post_id")}, video)
    print(f"✓ posted to TikTok ({st.get('status') or 'processing'}, {privacy})  [{pid}]")


def cmd_status(a):
    r = http("POST", f"{API}/post/publish/status/fetch/", {"publish_id": a.publish_id},
             {"Authorization": f"Bearer {token()}", "Content-Type": "application/json; charset=UTF-8"})
    print(json.dumps(r.get("data", r), indent=1))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("auth-url")
    s = sub.add_parser("login")
    s.add_argument("url", nargs="?", help="only if the automatic catch failed: the URL TikTok redirected you to")
    sub.add_parser("whoami")
    for name in ("draft", "upload"):  # "upload" = old name of draft
        s = sub.add_parser(name)
        s.add_argument("video", help="reel folder (→ <name>_tiktok.mp4) or an mp4")
        s.add_argument("--copy-caption", action="store_true")
        s.add_argument("--yes", action="store_true")
    s = sub.add_parser("direct")
    s.add_argument("video", help="reel folder (→ <name>_tiktok.mp4) or an mp4")
    s.add_argument("--privacy", default="auto", choices=["auto", *PRIVACY])
    s.add_argument("--no-comments", action="store_true")
    s.add_argument("--no-duet", action="store_true")
    s.add_argument("--no-stitch", action="store_true")
    s.add_argument("--cover-ms", type=int)
    s.add_argument("--brand-organic", action="store_true", help='commercial content: "Your brand" (promotes yourself)')
    s.add_argument("--brand-content", action="store_true", help='commercial content: "Branded content" (paid partnership)')
    s.add_argument("--yes", action="store_true")
    sub.add_parser("creator")
    s = sub.add_parser("status")
    s.add_argument("publish_id")
    a = p.parse_args()
    {"auth-url": cmd_auth_url, "login": cmd_login, "whoami": cmd_whoami, "draft": cmd_draft, "upload": cmd_draft,
     "direct": cmd_direct, "status": cmd_status, "creator": cmd_creator}[a.cmd](a)


if __name__ == "__main__":
    main()
