#!/usr/bin/env python3
"""
check_studio.py — open compositions in the running Remotion Studio (headless Chromium), play them
and report what breaks in PREVIEW only: page errors (e.g. React "Maximum update depth exceeded"),
console errors, Studio's own error overlay. Renders can be fine while the Studio preview crashes —
run this after a Remotion upgrade or a kit change, before telling the user to preview.

  tools/video/check_studio.py <composition-id> [...] [--url http://localhost:3000] [--play 8]
      [--seek 0.2,0.5,0.8] [--shots <dir>]

Needs Studio running (`npm start`). For each id: open <url>/<id>, wait for the canvas, then one
pass per --seek value: Space = play for --play seconds, Space = stop, then step forward
(Shift+→, 10 presses per 1.0) so the next pass plays a later part with its cuts and fx.
Errors seen during load/play are printed; with --shots a screenshot per composition goes to
<dir>/<id>.png.

Exit 0 = no errors in any composition, 1 = errors found, 2 = Studio not reachable.
Audio cannot be judged here (headless, no sound) — echoes/overlaps still need a human ear.
"""
import argparse
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _venv  # noqa: E402,F401
from playwright.sync_api import sync_playwright  # noqa: E402

IGNORE = ("favicon", "DevTools", "Download the React DevTools", "[HMR]", "webpack", "ResizeObserver loop")


def check(page, url, comp, play, seeks, shots, errors=None):
    errors = [] if errors is None else errors
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    page.on("crash", lambda *_: errors.append("crash: the page crashed (renderer died — often an endless render loop)"))
    page.on("console", lambda m: m.type == "error" and not any(s in m.text for s in IGNORE) and errors.append(f"console: {m.text[:300]}"))
    page.goto(f"{url}/{comp}", wait_until="domcontentloaded")
    try:
        page.wait_for_selector("canvas, video, [data-remotion-canvas], #remotion-canvas", timeout=30000)
    except Exception:
        pass
    page.wait_for_timeout(3000)
    for frac in seeks:
        page.keyboard.press("Space")
        page.wait_for_timeout(int(play * 1000))
        page.keyboard.press("Space")
        page.wait_for_timeout(500)
        if frac is not None:
            # step forward roughly frac of the way with Shift+Right (1 s per press in Studio)
            for _ in range(int(frac * 10)):
                page.keyboard.press("Shift+ArrowRight")
    overlay = page.locator("text=/Maximum update depth|Error:|Unhandled Runtime Error/").first
    try:
        if overlay.is_visible(timeout=500):
            errors.append("overlay: " + overlay.inner_text()[:300])
    except Exception:
        pass
    if shots:
        Path(shots).mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(Path(shots) / f"{comp}.png"))
    return list(dict.fromkeys(errors))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("comps", nargs="+")
    p.add_argument("--url", default="http://localhost:3000")
    p.add_argument("--play", type=float, default=8.0, help="seconds of playback per pass")
    p.add_argument("--seek", default="0,0.5", help="passes: fractions to step forward after each play (default 0,0.5)")
    p.add_argument("--shots", help="dir for one screenshot per composition")
    a = p.parse_args()
    try:
        urllib.request.urlopen(a.url, timeout=5)
    except Exception:
        print(f"✗ Studio not reachable at {a.url} — run `npm start` first", file=sys.stderr)
        return 2
    seeks = [float(x) for x in a.seek.split(",") if x != ""]
    bad = 0
    with sync_playwright() as pw:
        args = ["--autoplay-policy=no-user-gesture-required"]
        for comp in a.comps:
            # a fresh browser per composition: a 60 fps WebGL preview can take the whole browser down,
            # which must count against that composition only
            try:  # the installed Google Chrome (WebGL/WebCodecs like the user's preview), else Playwright's
                browser = pw.chromium.launch(channel="chrome", args=args)
            except Exception:
                browser = pw.chromium.launch(args=args)
            errs = []
            try:
                page = browser.new_page(viewport={"width": 1440, "height": 900})
                check(page, a.url, comp, a.play, seeks, a.shots, errs)
            except Exception as e:  # page/browser died mid-check: a finding, not a tool failure
                errs.append(f"page died: {str(e).splitlines()[0]}")
            try:
                browser.close()
            except Exception:
                pass
            errs = list(dict.fromkeys(errs))
            if errs:
                bad += 1
                print(f"✗ {comp}")
                for e in errs:
                    print(f"    {e}")
            else:
                print(f"✓ {comp}  no preview errors")
    print(f"{'✗' if bad else '✓'} {len(a.comps) - bad}/{len(a.comps)} composition(s) clean in Studio preview")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
