#!/usr/bin/env python3
"""
capture_app.py — real screenshots / screen recordings of a web app (logged in)
for product reels, driven by Playwright Chromium in a phone viewport.

  tools/video/capture_app.py login   <url> [--state F]                 # headed; log in and leave it open
  tools/video/capture_app.py inspect <url> [--state F] --out <dir>     # screenshot + visible text + clickable elements
  tools/video/capture_app.py shot    <url>… [--state F] --out <dir> [--full [--reveal] [--tile 4000]] [--dismiss <sel>]
  tools/video/capture_app.py run     <steps.json> [--state F] --out <dir> [--video] [--headed]

Session: `login` opens a visible browser at <url> (persistent profile in
--state, default `.auth/<host>/`, gitignored — a live session, never commit or
publish it) and exposes it on 127.0.0.1:9333. Log in and leave it open: the
other commands attach to it and work in their own tab (closed afterwards), so
logins kept in session cookies / sessionStorage work too. No polling — it just
waits until you quit it. With no live browser they launch the saved profile
headless (fine for apps whose login survives a restart).

Viewport: --device (default "iPhone 15 Pro" = 393×852 CSS px @3x → 1179×2556
PNGs, i.e. native 9:16-ish phone resolution for a Phone frame in Remotion).
--lang sets the browser locale (default el-GR). Every `goto` waits for the
route to load: networkidle (max 5 s), no "Φόρτωση/Loading" text or spinner left
(max 20 s), then --settle ms (default 3000; per step: "settle").

`shot --full --reveal` is for marketing sites whose sections fade in on scroll
(IntersectionObserver): it first scrolls the whole page in 0.6-viewport steps
(500 ms each) so every section is revealed, returns to the top, then takes the
full-page PNG — a plain --full shot leaves those sections blank.
`--tile N` also slices each full-page PNG into <name>_tNN.png strips of N px
(a 29 000 px page is past what a browser decodes as one image — kit ScrollPage
takes the strips as `src` list + `tileH`).
`--dismiss <sel>` clicks a cookie/consent button first if one is visible
(e.g. --dismiss "text=Αποδοχή"); no match is fine.

`inspect` is for finding selectors: writes <out>/inspect.png and
<out>/inspect.txt (visible text, then every button/link/input/textarea with a
suggested selector).

`run` executes a JSON list of steps (one key per step = the action):
  {"goto": "https://…", "settle": 5000}      {"click": "<selector>"}
  {"fill": ["<selector>", "text"]}           {"type": ["<selector>", "text", 45]}  (ms per key, looks human on video)
  {"press": "Enter"}                         {"wait": 1500}                      (ms)
  {"wait_for": "<selector>"}                 {"wait_gone": "<selector>"}         (e.g. a spinner: ".animate-spin")
  {"wait_idle": 20000} / {"wait_idle": [90000, 4000]}   (until the DOM is quiet 1.5 s / N ms, e.g. a streamed AI answer; timeout ms)
  {"scroll": 600}  (px, − = up; wheel at screen centre, so inner scroll areas move; or "bottom"/"top" for the page)  {"shot": "name", "full": false}      → <out>/<name>.png
  {"mark": "name"}                           (writes the video timestamp to <out>/marks.json — cut points for the reel)
click/fill/type/wait_for act on the first VISIBLE match. Selectors are Playwright selectors (`text=Σύνδεση`, `textarea`, `role=button[name="Send"]`, css).
--video (own browser, not the live one) records the whole run to <out>/run.mp4 (30 fps, ffmpeg) + marks.json —
at CSS resolution (393×852), so a timing/motion reference; the reel uses the sharp `shot` PNGs.
Outputs never overwrite footage elsewhere; re-running a steps file replaces its own outputs.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _venv  # noqa: E402,F401
import json  # noqa: E402
import shutil  # noqa: E402
import subprocess  # noqa: E402
import time  # noqa: E402
from urllib.parse import urlparse  # noqa: E402

from _paths import ROOT  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402


CDP_PORT = 9333  # `login` exposes the live browser here; the other commands attach to it


def default_state(url):
    return ROOT / ".auth" / (urlparse(url).hostname or "app")


def device_opts(pw, args):
    opts = dict(pw.devices[args.device])
    opts.pop("default_browser_type", None)
    opts["locale"] = args.lang
    # Full screen, not Safari's viewport (the preset subtracts its toolbars):
    # the capture fills a Phone frame edge to edge.
    # The Python presets carry no `screen`; --height overrides (852 = iPhone 15 Pro).
    opts["viewport"] = {"width": opts["viewport"]["width"], "height": args.height or opts["viewport"]["height"]}
    return opts


def live_browser(pw):
    """The browser `login` left open, or None."""
    try:
        return pw.chromium.connect_over_cdp(f"http://127.0.0.1:{CDP_PORT}", timeout=2000)
    except Exception:
        return None


def open_page(pw, args, state, headed=False, video_dir=None):
    """→ (page, close). Prefers the live `login` browser (works for apps that keep
    the login in session cookies / sessionStorage, lost when a browser quits): a
    new tab in it, phone-emulated over CDP, closed afterwards — the user's
    window stays. Otherwise a fresh persistent profile in `state`."""
    opts = device_opts(pw, args)
    live = None if video_dir else live_browser(pw)
    if live:
        ctx = live.contexts[0]
        page = ctx.new_page()
        vp = opts["viewport"]
        cdp = ctx.new_cdp_session(page)
        cdp.send("Emulation.setDeviceMetricsOverride", {"width": vp["width"], "height": vp["height"],
                 "deviceScaleFactor": opts.get("device_scale_factor", 1), "mobile": opts.get("is_mobile", True)})
        cdp.send("Emulation.setUserAgentOverride", {"userAgent": opts["user_agent"], "acceptLanguage": args.lang})
        if opts.get("has_touch"):
            cdp.send("Emulation.setTouchEmulationEnabled", {"enabled": True})
        print(f"  (attached to the live login browser on :{CDP_PORT})", flush=True)
        return page, page.close
    if video_dir:
        vp = opts["viewport"]
        sc = opts.get("device_scale_factor", 1)
        opts["record_video_dir"] = str(video_dir)
        # Playwright records at CSS px (a bigger size just pads with grey):
        # the video is a timing/motion reference — use `shot` PNGs for sharp frames.
        opts["record_video_size"] = {"width": vp["width"], "height": vp["height"]}
        if live_browser(pw):
            sys.exit("error: --video needs its own browser; quit the live login browser first "
                     "(and the app must keep its login across restarts), or capture stills with `shot` steps")
    Path(state).mkdir(parents=True, exist_ok=True)
    ctx = pw.chromium.launch_persistent_context(str(state), headless=not headed, **opts)
    page = ctx.pages[0] if ctx.pages else ctx.new_page()
    return page, ctx.close


LOADING_TEXT = ("Φόρτωση", "Loading", "Παρακαλώ περιμένετε")


def goto(page, url, settle=3000):
    """Load, then give the route time to fetch its data: brief networkidle
    (logged-in apps often never get there — sockets, polling), wait until no
    loading text/spinner is left (max 20 s), then `settle` ms for animations."""
    page.goto(url, wait_until="load")
    try:
        page.wait_for_load_state("networkidle", timeout=5000)
    except Exception:
        pass
    js = """(words) => !words.some(w => document.body.innerText.includes(w)) &&
                 !document.querySelector('.animate-spin,[aria-busy=true],[role=progressbar]')"""
    try:
        page.wait_for_function(js, arg=list(LOADING_TEXT), timeout=20000)
    except Exception:
        print("  ⚠ still loading after 20 s — captured anyway", flush=True)
    page.wait_for_timeout(settle)


def cmd_login(pw, args):
    state = Path(args.state or default_state(args.url))
    state.mkdir(parents=True, exist_ok=True)
    ctx = pw.chromium.launch_persistent_context(str(state), headless=False, args=[f"--remote-debugging-port={CDP_PORT}"],
                                                **device_opts(pw, args))
    page = ctx.pages[0] if ctx.pages else ctx.new_page()
    page.goto(args.url)
    print(f"Log in, then KEEP THIS BROWSER OPEN (minimise it; other windows/apps are fine) — capture commands "
          f"open their own tab in it. Quit it (Cmd+Q) when done. Profile: {state}", flush=True)
    ctx.wait_for_event("close", timeout=0)  # no polling
    print(f"✓ login browser closed (profile {state})")


INSPECT_JS = """
() => {
  const vis = el => { const r = el.getBoundingClientRect(); const s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.display !== 'none'; };
  const sel = el => {
    if (el.id) return '#' + el.id;
    const name = (el.getAttribute('aria-label') || el.innerText || el.placeholder || '').trim().split('\\n')[0].slice(0, 40);
    const tag = el.tagName.toLowerCase();
    if (el.placeholder) return `${tag}[placeholder="${el.placeholder}"]`;
    if (name) return `${tag}:has-text("${name}")`;
    return tag;
  };
  const els = [...document.querySelectorAll('button,a,input,textarea,select,[role=button],[contenteditable=true]')].filter(vis);
  return { text: document.body.innerText, els: els.map(e => ({ tag: e.tagName.toLowerCase(), sel: sel(e),
    label: (e.getAttribute('aria-label') || e.innerText || e.placeholder || e.value || '').trim().replace(/\\s+/g, ' ').slice(0, 60),
    href: e.getAttribute('href') || '' })) };
}
"""


def cmd_inspect(pw, args):
    out = Path(args.out); out.mkdir(parents=True, exist_ok=True)
    page, close = open_page(pw, args, args.state or default_state(args.url))
    goto(page, args.url, args.settle)
    page.screenshot(path=str(out / "inspect.png"))
    info = page.evaluate(INSPECT_JS)
    lines = [f"URL: {page.url}", "", "── visible text ──", info["text"].strip(), "", "── interactive ──"]
    lines += [f"{e['tag']:9} {e['sel']:50} {e['label']} {e['href']}" for e in info["els"]]
    (out / "inspect.txt").write_text("\n".join(lines))
    url = page.url
    close()
    print(f"✓ {out/'inspect.png'} + inspect.txt ({len(info['els'])} interactive elements, landed on {url})")


def reveal(page, step=0.6, pause=500):
    """Scroll top → bottom so scroll-triggered sections animate in, then back to the top."""
    vh = page.viewport_size["height"]; y = 0
    while y < page.evaluate("document.documentElement.scrollHeight") - vh:
        y += int(vh * step)
        page.evaluate(f"window.scrollTo(0, {y})"); page.wait_for_timeout(pause)
    page.wait_for_timeout(pause * 2)
    page.evaluate("window.scrollTo(0, 0)"); page.wait_for_timeout(pause * 2)


def tile(path, h):
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = None
    im = Image.open(path)
    n = (im.height + h - 1) // h
    for i in range(n):
        im.crop((0, i * h, im.width, min(im.height, (i + 1) * h))).save(path.with_name(f"{path.stem}_t{i:02d}.png"))
    print(f"  → {n} tiles of {h}px ({im.width}×{im.height})")


def cmd_shot(pw, args):
    out = Path(args.out); out.mkdir(parents=True, exist_ok=True)
    page, close = open_page(pw, args, args.state or default_state(args.urls[0]))
    for i, url in enumerate(args.urls, 1):
        goto(page, url, args.settle)
        if args.dismiss and vis(page, args.dismiss).count():
            vis(page, args.dismiss).click(); page.wait_for_timeout(600)
        if args.reveal:
            reveal(page)
        slug = (urlparse(url).path.strip("/").replace("/", "_") or "home")
        path = out / f"{i:02d}_{slug}.png"
        page.screenshot(path=str(path), full_page=args.full)
        print(f"  {path}")
        if args.tile:
            tile(path, args.tile)
    close()
    print(f"✓ {len(args.urls)} screenshot(s) in {out}")


WAIT_IDLE_JS = """
async ([quiet, timeout]) => {
  const t0 = performance.now(); let last = performance.now();
  const obs = new MutationObserver(() => { last = performance.now(); });
  obs.observe(document.body, { subtree: true, childList: true, characterData: true });
  while (performance.now() - last < quiet && performance.now() - t0 < timeout) await new Promise(r => setTimeout(r, 100));
  obs.disconnect();
}
"""


def vis(page, sel):
    """First *visible* match — apps often render a hidden desktop/mobile twin
    of an input; Playwright scrolls the visible one into view like a finger would."""
    return page.locator(sel).locator("visible=true").first


def cmd_run(pw, args):
    steps = json.loads(Path(args.steps).read_text())
    out = Path(args.out); out.mkdir(parents=True, exist_ok=True)
    first_url = next((s["goto"] for s in steps if "goto" in s), "app")
    vdir = out / "_video_tmp" if args.video else None
    page, close = open_page(pw, args, args.state or default_state(first_url), headed=args.headed, video_dir=vdir)
    t0 = time.time()
    marks = {}
    for st in steps:
        (act, arg), = [(k, v) for k, v in st.items() if k not in ("full", "settle")]
        print(f"  {time.time()-t0:6.2f}s {act} {arg}", flush=True)
        if act == "goto":
            goto(page, arg, st.get("settle", args.settle))
        elif act == "click":
            vis(page, arg).click()
        elif act == "fill":
            vis(page, arg[0]).fill(arg[1])
        elif act == "type":
            vis(page, arg[0]).press_sequentially(arg[1], delay=arg[2] if len(arg) > 2 else 45)
        elif act == "press":
            page.keyboard.press(arg)
        elif act == "wait":
            page.wait_for_timeout(arg)
        elif act == "wait_for":
            vis(page, arg).wait_for(timeout=30000)
        elif act == "wait_gone":
            page.locator(arg).first.wait_for(state="hidden", timeout=30000)
        elif act == "wait_idle":
            timeout, quiet = (arg if isinstance(arg, list) else [arg, 1500])
            page.evaluate(WAIT_IDLE_JS, [quiet, timeout])
        elif act == "scroll":
            if arg in ("bottom", "top"):
                page.evaluate(f"window.scrollTo({{top: {'document.body.scrollHeight' if arg == 'bottom' else 0}, behavior: 'smooth'}})")
            else:  # wheel at the screen centre → scrolls the inner scroll area under it, like a finger
                vp = page.viewport_size
                page.mouse.move(vp["width"] / 2, vp["height"] / 2)
                page.mouse.wheel(0, arg)
            page.wait_for_timeout(600)
        elif act == "shot":
            page.screenshot(path=str(out / f"{arg}.png"), full_page=st.get("full", False))
        elif act == "mark":
            marks[arg] = round(time.time() - t0, 2)
        else:
            sys.exit(f"error: unknown step '{act}'")
    video = page.video
    close()
    if marks:
        (out / "marks.json").write_text(json.dumps(marks, indent=2))
    if video:
        webm = Path(video.path())
        mp4 = out / "run.mp4"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(webm), "-r", "30", "-c:v", "libx264",
                        "-pix_fmt", "yuv420p", "-crf", "16", "-g", "15", "-movflags", "+faststart", str(mp4)], check=True)
        shutil.rmtree(vdir, ignore_errors=True)
        print(f"  video: {mp4} (marks are seconds from the run start; the video starts ~0.3 s before the first step)")
    print(f"✓ {len(steps)} steps → {out}")


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--device", default="iPhone 15 Pro")
    p.add_argument("--lang", default="el-GR")
    p.add_argument("--height", type=int, default=852, help="viewport height in CSS px (default 852 = full iPhone 15 Pro screen; 0 = preset)")
    p.add_argument("--settle", type=int, default=3000, help="ms to wait after a route has loaded (default 3000)")
    p.add_argument("--state", help="browser profile dir (default .auth/<host>/)")
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("login"); a.add_argument("url")
    a = sub.add_parser("inspect"); a.add_argument("url"); a.add_argument("--out", required=True)
    a = sub.add_parser("shot"); a.add_argument("urls", nargs="+"); a.add_argument("--out", required=True); a.add_argument("--full", action="store_true")
    a.add_argument("--reveal", action="store_true", help="scroll the page through first so scroll-triggered sections are shown (marketing sites)")
    a.add_argument("--tile", type=int, help="also slice full-page PNGs into strips of N px (<name>_tNN.png)")
    a.add_argument("--dismiss", help="selector of a cookie/consent button to click first, if visible")
    a = sub.add_parser("run"); a.add_argument("steps"); a.add_argument("--out", required=True)
    a.add_argument("--video", action="store_true"); a.add_argument("--headed", action="store_true")
    args = p.parse_args()
    with sync_playwright() as pw:
        {"login": cmd_login, "inspect": cmd_inspect, "shot": cmd_shot, "run": cmd_run}[args.cmd](pw, args)


if __name__ == "__main__":
    main()
