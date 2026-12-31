#!/usr/bin/env python3
"""
ig_publish.py — publish finished reels to Instagram from the terminal
(Instagram API with Facebook Login, Graph API): music from Instagram's own
catalog, trial reels, captions, stats. Nothing goes live without --yes.

  tools/video/ig_publish.py whoami
      token type / scopes / which Instagram accounts it can publish to, and
      how many API posts are left today (limit: 100 per 24 h)
  tools/video/ig_publish.py audio ["chill"] [--type music|original_sound] [--limit 10] [--get N]
      search Instagram's music that is cleared for API publishing (not the
      full in-app catalog; empty query = trending). --get N downloads result N
      (temporary download_url, ~1.5 days) to out/social/audio/<title - artist [id]>.mp3 to listen to;
      label songs Instagram gives no file for → the official 30 s iTunes/Deezer preview
  tools/video/ig_publish.py preview <video.mp4> --audio-id ID [--audio-volume 8] [--video-volume 100]
      local mp4 with that track mixed in at those volumes — Instagram itself
      can't preview a reel with attached audio, this is the closest
  tools/video/ig_publish.py publish <video.mp4> [--caption "…" | --caption-file f]   (default: caption.txt next to the video)
      [--audio-id ID|default --audio-volume 8 --video-volume 100]
      [--trial manual|auto] [--no-feed] [--thumb-offset 1500] [--dry-run] [--yes]
      resumable upload of the LOCAL file → container → wait FINISHED → publish.
      --trial: post as a trial reel (non-followers first); manual = you
      graduate it in the app, auto = Meta graduates it if it performs (SS_PERFORMANCE).
      Trials only work with video_url: with the direct (resumable) upload
      Instagram silently posts a NORMAL reel to all followers (found 2026-10-20:
      6 normal posts, then the same request via video_url came out a trial).
      So a trial is always staged: the file goes to $IG_STAGING_BUCKET (a
      Google Cloud / Firebase Storage bucket, gcloud CLI logged in), Instagram
      fetches it through a private download-token link, and the staged copy is
      deleted right after. Music (--audio-id) is ignored the same way on a
      direct upload (2026-11-13: a regular reel posted without its track; every
      trial with music had it), so anything with --audio-id is staged too; only
      a regular reel with no Instagram audio uses the direct upload. The direct
      upload is also flaky (2026-11-13: 3 of 4 failed with an empty error), so
      with IG_STAGING_BUCKET set every post is staged; direct only without one.
      Without --yes it only prints what would be posted.
  tools/video/ig_publish.py stats [--last 10]
      views / reach / likes / comments / saves / shares / avg watch time of the
      reels published with this tool (out/social/published.json)
  tools/video/ig_publish.py [--ig <account>] top [--last 50] [--sort views|saved|shares|…]
      the account's own reels ranked, also the ones posted by hand in the app
  tools/video/ig_publish.py [--ig <account>] download --out <dir> [--since 2026-01-01] [--until …] [--list]
      the account's own posts as files (reels, videos, photos, every carousel page; not stories), named
      <date>_<shortcode>[_n].mp4|jpg, + posts.json (caption, link, type). Only missing files are fetched; --list only
      prints what is there. A post whose file Instagram doesn't hand out (licensed music in it) is reported, not fetched

Default music: --audio-id default = $IG_DEFAULT_AUDIO_ID (repo .env), at
--audio-volume 8 (also the ceiling: IG_MAX_AUDIO_VOLUME, default 8) — an instrumental Instagram track that only fills the
silence under the voice (trials / organic). Prefer instrumental tracks that
come with a download_url (Instagram's production library); 30 s store previews
are for LISTENING only — never bake them into a published file (full
library downloads are fine, see below).

Music per reel — preferred (user, 2026-11-13): `audio "<mood>" --get N` downloads the full
library track, `preview <name>.mp4 --audio-id ID --audio-volume 8` mixes it under the voice;
the user's pick is saved as <name>_music.mp4 and posted as is (no --audio-id) here AND to
TikTok. Fallback (no downloadable track): plain <name>.mp4 + --audio-id; <name>_tiktok.mp4
has a CC0 bed baked in — never attach Instagram audio to a file with music (doubled).

Staging for trials: IG_STAGING_BUCKET=<bucket> in .env (e.g. a Firebase
Storage bucket — objects go to tmp/ig/ and are removed after publishing).

Config (never printed): META_ACCESS_TOKEN and optional IG_USER_ID from the
environment, else from the repo's .env (gitignored), else from the file in
$META_ENV_FILE. The token needs instagram_basic + instagram_content_publish
(+ pages_read_engagement, instagram_manage_insights for stats) and access to
the Instagram account's Facebook Page. IG_USER_ID can be left out when the
token sees exactly one Instagram account (or pass --ig <username|id>).
Log: every publish appends {video, media id, permalink, caption, audio, trial,
time} to out/social/published.json (all reels, used by stats) and to the reel
folder's own published.json.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _venv  # noqa: E402,F401
from _paths import ROOT  # noqa: E402

API = os.environ.get("META_API_VERSION", "v25.0")
GRAPH = f"https://graph.facebook.com/{API}"
RUPLOAD = f"https://rupload.facebook.com/ig-api-upload/{API}"
SOCIAL = ROOT / "out" / "social"
LOG = SOCIAL / "published.json"
AUDIO_CACHE = SOCIAL / "audio_search.json"
NEEDED = ["instagram_basic", "instagram_content_publish"]


# ── config / http ─────────────────────────────────────────────────────────
def load_env():
    for f in (ROOT / ".env", None):  # None: META_ENV_FILE, which .env itself may set
        f = f or Path(os.environ.get("META_ENV_FILE") or os.devnull).expanduser()
        if f.exists():
            for ln in f.read_text(encoding="utf-8").splitlines():
                m = re.match(r"^\s*([A-Z_][A-Z0-9_]*)\s*=\s*(.*)$", ln)
                if m and not os.environ.get(m[1]):
                    os.environ[m[1]] = m[2].strip().strip("'\"")
    if not os.environ.get("META_ACCESS_TOKEN"):
        sys.exit("Error: no META_ACCESS_TOKEN (env, repo .env, or $META_ENV_FILE)")
    return os.environ["META_ACCESS_TOKEN"]


def call(method, path, token, params=None, base=GRAPH, data=None, headers=None, as_json=False):
    params = dict(params or {})
    url = f"{base}/{path.lstrip('/')}"
    body = None
    if as_json:  # nested objects (trial_params, audio_configuration) as real JSON, like Meta's examples
        body = json.dumps(params).encode()
        headers = {**(headers or {}), "Content-Type": "application/json", "Authorization": f"Bearer {token}"}
    elif method == "GET":
        params["access_token"] = token
        url += "?" + urllib.parse.urlencode(params)
    elif data is not None:
        body = data
    else:
        params["access_token"] = token
        body = urllib.parse.urlencode({k: (json.dumps(v) if isinstance(v, (dict, list)) else v) for k, v in params.items()}).encode()
    req = urllib.request.Request(url, data=body, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=600) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        try:
            err = json.load(e).get("error", {})
        except json.JSONDecodeError:
            err = {"message": str(e)}
        raise SystemExit(f"Error: {method} {path}: {err.get('message')} (code {err.get('code')}, {err.get('error_subcode', '')})")


def ig_accounts(token):
    pages = call("GET", "me/accounts", token, {"fields": "name,instagram_business_account{id,username,followers_count}"})
    return [(p["name"], p["instagram_business_account"]) for p in pages.get("data", []) if p.get("instagram_business_account")]


def ig_user(token, want=None):
    want = want or os.environ.get("IG_USER_ID")
    accs = ig_accounts(token)
    if want:
        for _, a in accs:
            if want in (a["id"], a.get("username")):
                return a["id"], a.get("username")
        if want.isdigit():
            return want, None
        sys.exit(f"Error: Instagram account {want!r} not visible to this token")
    if len(accs) == 1:
        return accs[0][1]["id"], accs[0][1].get("username")
    sys.exit("Error: " + ("the token sees no Instagram account — run whoami" if not accs else
                          f"several Instagram accounts ({', '.join(a.get('username', a['id']) for _, a in accs)}): pass --ig or set IG_USER_ID"))


# ── commands ──────────────────────────────────────────────────────────────
def cmd_whoami(a, token):
    d = call("GET", "debug_token", token, {"input_token": token}).get("data", {})
    scopes = d.get("scopes", [])
    print(f"token: {d.get('type')} · app {d.get('application')} · valid {d.get('is_valid')} · "
          f"expires {'never' if not d.get('expires_at') else datetime.fromtimestamp(d['expires_at']).isoformat()}")
    missing = [s for s in NEEDED + ["instagram_manage_insights"] if s not in scopes]
    print("scopes:", ", ".join(scopes))
    if missing:
        print(f"✗ missing: {', '.join(missing)} — publishing needs instagram_basic + instagram_content_publish, stats need instagram_manage_insights")
    accs = ig_accounts(token)
    if not accs:
        print("✗ no Instagram account visible (missing scopes, or the account isn't linked to a Page this token can access)")
        return
    for page, acc in accs:
        line = f"  @{acc.get('username')}  id {acc['id']}  ({acc.get('followers_count')} followers, Page “{page}”)"
        if not missing:
            lim = call("GET", f"{acc['id']}/content_publishing_limit", token, {"fields": "quota_usage,config"}).get("data", [{}])[0]
            line += f"  · {lim.get('quota_usage', '?')}/{lim.get('config', {}).get('quota_total', 100)} API posts in 24 h"
        print(line)


def cmd_audio(a, token):
    uid, _ = ig_user(token, a.ig)
    q = {"audio_type": a.type, "user_id": uid, "limit": a.limit}
    if a.query:
        q["search_query"] = a.query
    r = call("GET", "ig_audio", token, q)
    res = (r.get("audio") or r.get("data") or [])[: a.limit]  # the API answers under "audio" (docs: "data")
    SOCIAL.mkdir(parents=True, exist_ok=True)
    cache = json.loads(AUDIO_CACHE.read_text()) if AUDIO_CACHE.exists() else {}
    for i, r in enumerate(res, 1):
        cache[str(r["audio_id"])] = {**r, "fetched": time.time()}
        dur = (r.get("duration_in_ms") or 0) / 1000
        print(f"{i:>2}. {r['audio_id']}  {r.get('title')} — {r.get('display_artist') or r.get('ig_username')}  "
              f"{int(dur // 60)}:{int(dur % 60):02d}  ads:{'y' if r.get('is_ads_eligible') else 'n'}  "
              f"{r.get('on_platform_audio_preview_link') or ''}")
    AUDIO_CACHE.write_text(json.dumps(cache, ensure_ascii=False, indent=1))
    if a.get:
        r = res[a.get - 1]
        f = download_audio(str(r["audio_id"]), cache)
        print(f"✓ {f.relative_to(ROOT)} — listen before choosing")
    print(f"✓ {len(res)} result(s) for {a.type} {a.query or '(trending)'} — use the id with preview / publish --audio-id")


def store_preview(title, artist):
    """Official 30 s preview clip of a song (iTunes Search API, else Deezer) —
    for listening / local previews of label songs Instagram gives no file for."""
    norm = lambda x: re.sub(r"[^a-z0-9]", "", x.lower())
    try:
        q = urllib.parse.urlencode({"term": f"{title} {artist}", "entity": "song", "limit": 5})
        for x in json.load(urllib.request.urlopen("https://itunes.apple.com/search?" + q, timeout=20))["results"]:
            if norm(title)[:12] in norm(x["trackName"]) and x.get("previewUrl"):
                return x["previewUrl"]
        q = urllib.parse.urlencode({"q": f"{title} {artist}"})
        for x in json.load(urllib.request.urlopen("https://api.deezer.com/search?" + q, timeout=20)).get("data", []):
            if norm(title)[:12] in norm(x["title"]) and x.get("preview"):
                return x["preview"]
    except (urllib.error.URLError, KeyError, json.JSONDecodeError):
        pass
    return None


def download_audio(audio_id, cache=None):
    cache = cache or (json.loads(AUDIO_CACHE.read_text()) if AUDIO_CACHE.exists() else {})
    r = cache.get(audio_id)
    if not r:
        sys.exit(f"Error: audio {audio_id} not in the search cache — run `audio` first (its download_url expires after ~1.5 days)")
    url, clip = r.get("download_url"), ""
    if not url:
        # big-label songs come without a file: use the official 30 s store preview of the same song
        url = store_preview(r.get("title", ""), r.get("display_artist", ""))
        if not url:
            sys.exit(f"Error: no file for {r.get('title')} — {r.get('display_artist')} (label music isn't downloadable, no store preview found); "
                     f"listen at {r.get('on_platform_audio_preview_link') or 'the Instagram app'} — it can still be attached with --audio-id")
        clip = " (30s preview)"
    folder = SOCIAL / "audio"
    have = [f for f in folder.glob("*.mp3") if f.name.endswith(f"[{audio_id}].mp3")] if folder.exists() else []
    if have:
        return have[0]
    name = re.sub(r"[^\w\- ]", "", f"{r.get('title')} - {r.get('display_artist') or r.get('ig_username')}").strip()
    out = folder / f"{name}{clip} [{audio_id}].mp3"  # readable in Finder, id kept for --audio-id
    folder.mkdir(parents=True, exist_ok=True)
    raw = folder / f".{audio_id}.download"
    try:
        urllib.request.urlretrieve(url, raw)
    except urllib.error.URLError as e:
        sys.exit(f"Error: download failed ({e}) — the link may have expired, search again")
    # Instagram serves fragmented (DASH) MP4 that QuickTime / Quick Look won't
    # play — transcode to a plain mp3 anyone can open
    ok = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(raw), "-c:a", "libmp3lame", "-q:a", "2", str(out)]).returncode == 0
    raw.unlink(missing_ok=True)
    if not ok:
        sys.exit("Error: could not convert the downloaded audio")
    return out


def cmd_preview(a, token):
    track = download_audio(a.audio_id)
    out = a.video.with_name(f"{a.video.stem}_ig-{a.audio_id}.mp4")
    graph = (f"[1:a]volume={a.audio_volume / 100:.3f}[m];[0:a]volume={a.video_volume / 100:.3f}[v];"
             f"[v][m]amix=inputs=2:duration=first:normalize=0[a]")
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(a.video), "-i", str(track), "-filter_complex", graph,
           "-map", "0:v", "-map", "[a]", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", str(out)]
    if subprocess.run(cmd).returncode != 0:
        sys.exit("Error: ffmpeg mix failed")
    print(f"✓ {out}  (approximation: Instagram's own mix may differ slightly)")


def cmd_publish(a, token):
    video = a.video.resolve()
    if not video.exists():
        sys.exit(f"Error: {video} not found")
    cap_file = a.caption_file or (video.parent / "caption.txt" if (video.parent / "caption.txt").exists() else None)
    caption = a.caption if a.caption is not None else (cap_file.read_text(encoding="utf-8").strip() if cap_file else "")
    if a.audio_id and re.search(r"_(music|tiktok)$", video.stem):
        print("  ⚠ this file already has a baked-in music bed — with --audio-id the music would double (upload <name>.mp4)")
    # direct uploads silently drop trial_params AND audio_configuration — both need a video_url
    if (a.trial or a.audio_id) and not a.video_url and not os.environ.get("IG_STAGING_BUCKET"):
        sys.exit("Error: a trial or Instagram music needs a video_url (direct uploads silently drop both) — "
                 "set IG_STAGING_BUCKET in .env or pass --video-url")
    cap = int(os.environ.get("IG_MAX_AUDIO_VOLUME", 8))  # user's rule: music never above 8 (it only fills the silence)
    if a.audio_volume > cap:
        sys.exit(f"Error: --audio-volume {a.audio_volume} is above the {cap} ceiling (IG_MAX_AUDIO_VOLUME)")
    if a.audio_id == "default":
        a.audio_id = os.environ.get("IG_DEFAULT_AUDIO_ID") or sys.exit("Error: --audio-id default needs IG_DEFAULT_AUDIO_ID in .env")
    uid, uname = ig_user(token, a.ig)
    params = {"media_type": "REELS", "caption": caption}
    if a.video_url:  # Instagram fetches the file itself (the path every official example uses)
        params["video_url"] = a.video_url
    else:
        params["upload_type"] = "resumable"
    if not a.trial:  # a trial goes to non-followers only — share_to_feed=true made Instagram post the 20261019 trials as normal reels
        params["share_to_feed"] = not a.no_feed
    if a.audio_id:
        params["audio_configuration"] = {"audio_id": a.audio_id, "audio_volume": a.audio_volume, "video_volume": a.video_volume}
    if a.trial:
        params["trial_params"] = {"graduation_strategy": "MANUAL" if a.trial == "manual" else "SS_PERFORMANCE"}
    if a.thumb_offset is not None:
        params["thumb_offset"] = a.thumb_offset
    size = video.stat().st_size
    print(f"→ @{uname or uid}  {video.name}  ({size / 1e6:.1f} MB)")
    print(f"  {'TRIAL (' + a.trial + ') → non-followers only' if a.trial else 'regular reel · feed ' + ('no' if a.no_feed else 'yes')}"
          + (f" · audio {a.audio_id} (music {a.audio_volume} / voice {a.video_volume})" if a.audio_id else " · no Instagram audio"))
    print("  caption: " + caption.replace("\n", "\n           "))
    if a.dry_run or not a.yes:
        print("(not published — add --yes to post it)")
        return
    staged = None
    if not a.video_url and (a.trial or a.audio_id or os.environ.get("IG_STAGING_BUCKET")):
        staged, params["video_url"] = stage(video)
        params.pop("upload_type", None)
        a.video_url = params["video_url"]
    try:
        c = call("POST", f"{uid}/media", token, params, as_json=True)
        cid = c["id"]
        wait_and_upload(a, cid, token, video, size)
    finally:
        if staged:
            unstage(staged)
    media = call("POST", f"{uid}/media_publish", token, {"creation_id": cid})["id"]
    _publish_tail(a, token, uid, uname, video, caption, params, media)


def _gcloud(*args):
    """gcloud storage …; gcloud's bundled Python check breaks on new Pythons
    (ssl.PROTOCOL_TLSv1 gone), so point it at an older one when available."""
    env = dict(os.environ)
    if "CLOUDSDK_PYTHON" not in env:
        for v in ("3.12", "3.13", "3.11"):
            for d in ("/opt/homebrew/bin", "/usr/local/bin"):
                if Path(f"{d}/python{v}").exists():
                    env["CLOUDSDK_PYTHON"] = f"{d}/python{v}"
                    break
            if "CLOUDSDK_PYTHON" in env:
                break
    r = subprocess.run(["gcloud", "storage", *args], capture_output=True, text=True, env=env)
    if r.returncode != 0:
        sys.exit(f"Error: gcloud storage {args[0]} failed: {r.stderr.strip()[-300:]}")


def stage(video):
    """Copy the video to $IG_STAGING_BUCKET/tmp/ig/ with a Firebase download
    token → (gs path, private https link Instagram can fetch)."""
    import uuid
    bucket = os.environ["IG_STAGING_BUCKET"].removeprefix("gs://")
    obj = f"tmp/ig/{uuid.uuid4().hex[:8]}-{video.name}"
    tok = uuid.uuid4()
    print(f"  staging on gs://{bucket}/{obj} (trials and music need a video_url)…")
    _gcloud("cp", str(video), f"gs://{bucket}/{obj}", "--content-type=video/mp4")
    _gcloud("objects", "update", f"gs://{bucket}/{obj}", f"--custom-metadata=firebaseStorageDownloadTokens={tok}")
    url = f"https://firebasestorage.googleapis.com/v0/b/{bucket}/o/{urllib.parse.quote(obj, safe='')}?alt=media&token={tok}"
    return f"gs://{bucket}/{obj}", url


def unstage(gs_path):
    _gcloud("rm", gs_path)
    print(f"  staged copy removed ({gs_path})")


def wait_and_upload(a, cid, token, video, size):
    """Direct upload (unless Instagram fetches a video_url), then wait for FINISHED."""
    print(f"  container {cid} — {'Instagram fetches the video_url…' if a.video_url else 'uploading…'}")
    up = {} if a.video_url else call("POST", cid, token, base=RUPLOAD, data=video.read_bytes(),
              headers={"Authorization": f"OAuth {token}", "offset": "0", "file_size": str(size)})
    if not up.get("success", True):
        sys.exit(f"Error: upload failed: {up}")
    for _ in range(40):  # ≤ 10 min
        st = call("GET", cid, token, {"fields": "status_code,status"})
        if st.get("status_code") == "FINISHED":
            break
        if st.get("status_code") in ("ERROR", "EXPIRED"):
            sys.exit(f"Error: container {st.get('status_code')}: {st.get('status')}")
        time.sleep(15)
    else:
        sys.exit(f"Error: container {cid} still processing after 10 min — publish later with the same id")


def _publish_tail(a, token, uid, uname, video, caption, params, media):
    info = call("GET", media, token, {"fields": "permalink,timestamp"})
    SOCIAL.mkdir(parents=True, exist_ok=True)
    log = json.loads(LOG.read_text()) if LOG.exists() else []
    log.append({"video": str(video.relative_to(ROOT) if video.is_relative_to(ROOT) else video), "media_id": media,
                "permalink": info.get("permalink"), "account": uname or uid, "caption": caption,
                "audio": params.get("audio_configuration"), "trial": a.trial, "feed": params.get("share_to_feed"),
                "published": info.get("timestamp") or datetime.now(timezone.utc).isoformat()})
    LOG.write_text(json.dumps(log, ensure_ascii=False, indent=1))
    local = video.parent / "published.json"  # the reel's own folder (render.py layout)
    mine = json.loads(local.read_text()) if local.exists() else []
    local.write_text(json.dumps(mine + [log[-1]], ensure_ascii=False, indent=1))
    print(f"✓ published {media}  {info.get('permalink')}")


STAT_METRICS = "views,reach,likes,comments,saved,shares,ig_reels_avg_watch_time"


def cmd_stats(a, token):
    log = json.loads(LOG.read_text()) if LOG.exists() else []
    if not log:
        sys.exit("Error: nothing published with this tool yet (out/social/published.json)")
    rows, gone = [], []
    for e in [e for e in log if e.get("media_id")][-a.last:]:  # failed publishes have no media id
        name = Path(e["video"]).stem[:34]
        try:
            ins = call("GET", f"{e['media_id']}/insights", token, {"metric": STAT_METRICS}).get("data", [])
        except SystemExit as err:  # deleted in the app (the API can't delete) or otherwise unreadable
            gone.append(f"{name}  {e['media_id']}  — {err}")
            continue
        v = {m["name"]: (m.get("values") or [{}])[0].get("value") for m in ins}
        rows.append((name, "trial" if e.get("trial") else "reel", v))
    print(f"{'reel':<35}{'kind':<6}{'views':>7}{'reach':>7}{'likes':>6}{'cmts':>5}{'saves':>6}{'shares':>7}{'avg s':>7}")
    for name, kind, v in rows:
        avg = (v.get("ig_reels_avg_watch_time") or 0) / 1000
        print(f"{name:<35}{kind:<6}{v.get('views') or 0:>7}{v.get('reach') or 0:>7}{v.get('likes') or 0:>6}"
              f"{v.get('comments') or 0:>5}{v.get('saved') or 0:>6}{v.get('shares') or 0:>7}{avg:>7.1f}")
    for g in gone:
        print(f"skipped (deleted?) {g}")


def cmd_top(a, token):
    uid, uname = ig_user(token, a.ig)
    reels, after = [], None
    while len(reels) < a.last:
        q = {"fields": "id,caption,media_product_type,timestamp,permalink", "limit": 50}
        if after:
            q["after"] = after
        page = call("GET", f"{uid}/media", token, q)
        reels += [m for m in page.get("data", []) if m.get("media_product_type") == "REELS"]
        after = page.get("paging", {}).get("cursors", {}).get("after") if page.get("paging", {}).get("next") else None
        if not after:
            break
    rows, failed = [], []
    for m in reels[:a.last]:
        try:
            ins = call("GET", f"{m['id']}/insights", token, {"metric": STAT_METRICS}).get("data", [])
        except SystemExit as err:
            failed.append(f"{m.get('permalink')}  — {err}")
            continue
        v = {i["name"]: (i.get("values") or [{}])[0].get("value") or 0 for i in ins}
        rows.append((v, m))
    rows.sort(key=lambda x: -x[0].get(a.sort, 0))
    print(f"@{uname or uid}: {len(rows)} reels, sorted by {a.sort}")
    print(f"{'date':<11}{'views':>7}{'reach':>7}{'likes':>6}{'cmts':>5}{'saves':>6}{'shares':>7}{'avg s':>7}  caption / link")
    for v, m in rows:
        cap = " ".join((m.get("caption") or "").split())[:70]
        print(f"{m['timestamp'][:10]:<11}{v.get('views', 0):>7}{v.get('reach', 0):>7}{v.get('likes', 0):>6}{v.get('comments', 0):>5}"
              f"{v.get('saved', 0):>6}{v.get('shares', 0):>7}{v.get('ig_reels_avg_watch_time', 0) / 1000:>7.1f}  {cap}  {m.get('permalink')}")
    for f in failed:
        print(f"no stats: {f}")


def cmd_download(a, token):
    uid, uname = ig_user(token, a.ig)
    kid = "id,media_type,media_url"
    posts, after = [], None
    while True:
        q = {"fields": f"{kid},media_product_type,timestamp,permalink,caption,children{{{kid}}}", "limit": 50}
        if after:
            q["after"] = after
        page = call("GET", f"{uid}/media", token, q)
        data = page.get("data", [])
        posts += [m for m in data if a.since <= m["timestamp"][:10] <= a.until]
        after = page.get("paging", {}).get("cursors", {}).get("after") if page.get("paging", {}).get("next") else None
        if not after or not data:
            break
    posts.sort(key=lambda m: m["timestamp"])
    jobs, missing, rec = [], [], []
    for m in posts:
        name = f"{m['timestamp'][:10]}_{m['permalink'].rstrip('/').split('/')[-1]}"
        kids = m.get("children", {}).get("data") or [m]
        files = []
        for i, k in enumerate(kids, 1):
            f = name + (f"_{i}" if len(kids) > 1 else "") + (".mp4" if k.get("media_type") == "VIDEO" else ".jpg")
            if k.get("media_url"):
                jobs.append((k["media_url"], a.out / f))
                files.append(f)
            else:
                missing.append(f"{f}  {m['permalink']}")
        rec.append({"files": files, "type": m.get("media_product_type"), "time": m["timestamp"], "link": m["permalink"], "caption": m.get("caption", "")})
        if a.list:
            print(f"{m['timestamp'][:10]}  {m.get('media_product_type', ''):<6}{len(kids):>3}  {' '.join((m.get('caption') or '').split())[:80]}  {m['permalink']}")
    got = 0
    if not a.list:
        a.out.mkdir(parents=True, exist_ok=True)

        def fetch(job):
            url, f = job
            if f.exists():
                return 0
            tmp = f.with_suffix(".part")
            try:
                with urllib.request.urlopen(url, timeout=120) as r, tmp.open("wb") as o:
                    shutil.copyfileobj(r, o)
            except OSError as e:
                tmp.unlink(missing_ok=True)
                missing.append(f"{f.name}  {e}")
                return 0
            tmp.replace(f)
            return 1

        with ThreadPoolExecutor(6) as ex:
            got = sum(ex.map(fetch, jobs))
        (a.out / "posts.json").write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
    for x in missing:
        print(f"no file: {x}")
    print(f"✓ @{uname or uid}: {len(posts)} posts, {len(jobs)} files" + ("" if a.list else f", {got} new → {a.out}"))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--ig", help="Instagram username or id (default IG_USER_ID / the only one the token sees)")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("whoami")
    s = sub.add_parser("audio")
    s.add_argument("query", nargs="?", default="")
    s.add_argument("--type", default="music", choices=["music", "original_sound"])
    s.add_argument("--limit", type=int, default=10)
    s.add_argument("--get", type=int, help="download result N to listen to")
    s = sub.add_parser("preview")
    s.add_argument("video", type=Path)
    s.add_argument("--audio-id", required=True)
    s.add_argument("--audio-volume", type=int, default=8)
    s.add_argument("--video-volume", type=int, default=100)
    s = sub.add_parser("publish")
    s.add_argument("video", type=Path)
    g = s.add_mutually_exclusive_group()
    g.add_argument("--caption")
    g.add_argument("--caption-file", type=Path)
    s.add_argument("--audio-id", help='Instagram audio id, or "default" ($IG_DEFAULT_AUDIO_ID)')
    s.add_argument("--audio-volume", type=int, default=8, help="music level 1–100 (default 8: just fills the silence)")
    s.add_argument("--video-volume", type=int, default=100)
    s.add_argument("--trial", choices=["manual", "auto"])
    s.add_argument("--no-feed", action="store_true", help="Reels tab only, not the main grid")
    s.add_argument("--thumb-offset", type=int, help="cover frame, ms into the video")
    s.add_argument("--video-url", help="public URL of the same file: Instagram fetches it instead of the direct upload")
    s.add_argument("--dry-run", action="store_true")
    s.add_argument("--yes", action="store_true", help="actually publish")
    s = sub.add_parser("stats")
    s.add_argument("--last", type=int, default=10)
    s = sub.add_parser("top")
    s.add_argument("--last", type=int, default=50, help="how many of the newest reels to look at")
    s.add_argument("--sort", default="views", choices=STAT_METRICS.split(","))
    s = sub.add_parser("download")
    s.add_argument("--out", type=Path, required=True)
    s.add_argument("--since", default="0000")
    s.add_argument("--until", default="9999")
    s.add_argument("--list", action="store_true", help="only print the posts")
    a = p.parse_args()
    token = load_env()
    {"whoami": cmd_whoami, "audio": cmd_audio, "preview": cmd_preview, "publish": cmd_publish, "stats": cmd_stats, "top": cmd_top, "download": cmd_download}[a.cmd](a, token)


if __name__ == "__main__":
    main()
