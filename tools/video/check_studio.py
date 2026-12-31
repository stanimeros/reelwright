#!/usr/bin/env python3
"""
check_studio.py — play compositions in the running Remotion Studio (headless Chrome) and report what is wrong in PREVIEW:
page errors, stalls and low frame rate, footage that is heavy to play, black footage inside a take. Renders can be fine
while the preview crashes or stutters, so run this before telling the user to look.

  tools/video/check_studio.py <composition-id> [...] [--fix] [--full] [--url http://localhost:3000] [--shots <dir>]

Fast by default (~15 s per reel): plays the first 6 s, enough to load every layer. --full plays the whole reel in real time, in
pieces of --play seconds (each in a fresh browser: on this machine a Chrome started by a script closes itself after 30 s);
only when a stall must be found. It reads Studio's own time code on every screen refresh and lists
  stall   the time code stood still > 150 ms while playing: when, how long
  fps     frames really shown per second (a 60 fps reel on a 60 Hz screen: ~55-60 is smooth, under 85% is a warning)
  heavy   files the page loaded without a light copy (make_proxies.py), HEVC/HDR footage, keyframes > 1 s apart, moov at the end
  black   black picture inside a take that is played (prep_media --only was run before the cut changed)
  error   page errors, console errors, Studio's error overlay, a page that dies
--fix     makes the missing/outdated light copies FIRST, then plays once. Black or badly encoded footage is not touched: it prints the
          prep_media.py command, because that rewrites footage the reel renders from.

Close other heavy work first: a busy machine stalls every preview (the load is printed; > 1 per core = don't trust the stalls).
Exit 0 = nothing to report, 1 = something found, 2 = Studio not reachable. No sound here: echoes still need a human ear.
"""
import argparse
import os
import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from urllib.parse import unquote, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _venv  # noqa: E402,F401
import _heavy  # noqa: E402
from _paths import ROOT  # noqa: E402
import _takes as TK  # noqa: E402
import make_proxies  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

IGNORE = ("favicon", "DevTools", "Download the React DevTools", "[HMR]", "webpack", "ResizeObserver loop", "position-visibility")
# Studio shows two time codes "MM:SS.FF": the length and the current time (in that order in the page)
CODES = "[...document.querySelectorAll('*')].filter(e => !e.children.length && /^\\d\\d:\\d\\d\\.\\d\\d/.test(e.textContent || ''))"
SAMPLER = "() => { const t0 = performance.now(); let el; window.__s = []; const f = () => { if (!el || !el.isConnected) { const q = " + CODES + "; el = q[q.length - 1]; } window.__s.push([performance.now() - t0, el ? el.textContent : '']); requestAnimationFrame(f); }; f(); }"


def seconds(code, fps):
    m = re.match(r"(\d+):(\d+)\.(\d+)", code or "")
    return int(m[1]) * 60 + int(m[2]) + int(m[3]) / fps if m else 0.0


def open_page(pw, url, comp, errors, files):
    args = ["--autoplay-policy=no-user-gesture-required"]
    try:  # the installed Google Chrome (H.264, WebGL like the user's preview), else Playwright's
        browser = pw.chromium.launch(channel="chrome", args=args)
    except Exception:
        browser = pw.chromium.launch(args=args)
    page = browser.new_page(viewport={"width": 1440, "height": 900})
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
    page.on("crash", lambda *_: errors.append("the page crashed"))
    page.on("console", lambda m: m.type == "error" and not any(s in m.text for s in IGNORE) and errors.append(f"console: {m.text[:300]}"))
    page.on("request", lambda r: re.search(r"\.(mov|mp4|m4v|webm)$", urlparse(r.url).path) and files.add(unquote(urlparse(r.url).path)))
    page.goto(f"{url}/{comp}", wait_until="domcontentloaded")
    try:
        page.wait_for_function(f"() => {CODES}.length > 1", timeout=20000)
    except Exception:
        errors.append("the composition did not open (no time code)")
    page.wait_for_timeout(2500)
    return browser, page


def play(pw, url, comp, piece, quick, shots):
    """→ errors, files, stalls [(at s, ms)], frames shown, wall ms, reel length"""
    errors, files, stalls, shown, wall, start, length, fps = [], set(), [], 0, 0.0, 0, None, 60
    while length is None or start < length - 0.5:
        browser = None
        try:
            browser, page = open_page(pw, url, comp, errors, files)
            if length is None:
                mfps = page.evaluate("() => { const t = document.body.innerText.match(/(\\d+(?:\\.\\d+)?)\\s*FPS/i); return t ? +t[1] : 0 }")
                fps = mfps or fps
                length = seconds(page.evaluate(f"() => {CODES}[0]?.textContent"), fps)
                if not length:
                    break
            for _ in range(int(start)):
                page.keyboard.press("Shift+ArrowRight")
            page.wait_for_timeout(1500)
            page.evaluate(SAMPLER)
            page.keyboard.press("Space")
            page.wait_for_timeout(int(min(piece, max(1.5, length - start - 0.3)) * 1000))
            s = page.evaluate("window.__s")
            page.keyboard.press("Space")
            overlay = page.locator("text=/Maximum update depth|Unhandled Runtime Error/").first
            if overlay.count() and overlay.is_visible():
                errors.append("overlay: " + overlay.inner_text()[:300])
            if shots:
                Path(shots).mkdir(parents=True, exist_ok=True)
                page.screenshot(path=str(Path(shots) / f"{comp}_{int(start)}s.png"))
            last, n, first = None, 0, None
            for t, code in s:
                if last is None or code != last[1]:
                    if last is not None:
                        first = first or t
                        n += 1
                        # the piece's very first change = Space being pressed; a loop back to 0 = the end of the reel
                        if n > 1 and t - last[0] > 150:
                            stalls.append((round(seconds(last[1], fps), 1), round(t - last[0])))
                    last = (t, code)
            end = s[-1][0] if s else 0
            if last and end - last[0] > 400:
                stalls.append((round(seconds(last[1], fps), 1), round(end - last[0])))
            if not n:
                errors.append(f"nothing plays from {start} s")
            shown, wall = shown + n, wall + (end - (first or 0))
        except Exception as e:  # died mid-check: a finding, not a tool failure
            errors.append(f"page died near {start} s: {str(e).splitlines()[0][:160]}")
        finally:
            try:
                browser and browser.close()
            except Exception:
                pass
        if quick:
            break
        start += int(piece)
    return list(dict.fromkeys(errors)), files, stalls, shown, wall, length or 0, fps


def local(path):  # /static-abc123/client/clips/x.mov → public/client/clips/x.mov
    return ROOT / "public" / re.sub(r"^/static-[^/]+/", "", path).lstrip("/")


def encoding(f):
    v = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=codec_name,color_transfer", "-of", "csv=p=0", str(f)], capture_output=True, text=True).stdout.strip()
    keys = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-read_intervals", "%+6", "-skip_frame", "nokey", "-show_entries", "frame=pts_time", "-of", "csv=p=0", str(f)], capture_output=True, text=True).stdout.replace(",", "").split()
    out = []
    if "hevc" in v or "arib" in v or "2084" in v:
        out.append("HEVC/HDR")
    if len(keys) > 1 and max(float(b) - float(a) for a, b in zip(keys, keys[1:])) > 1.05:
        out.append("keyframes > 1 s apart")
    with open(f, "rb") as h:  # top-level atoms: moov must come before mdat
        order = []
        while len(order) < 12:
            head = h.read(16)
            if len(head) < 8:
                break
            size, kind = int.from_bytes(head[:4], "big"), head[4:8]
            order.append(kind)
            size = int.from_bytes(head[8:16], "big") if size == 1 else size
            if size < 8:
                break
            h.seek(size - len(head), 1)
    if b"moov" in order and b"mdat" in order and order.index(b"moov") > order.index(b"mdat"):
        out.append("moov at the end")
    return out


def black(folder):
    """black picture inside the takes of the reel's takes.js"""
    out = []
    for t in TK.load(folder / "takes.js"):
        f, a, b = t["media"], t["from"], t["to"]
        if not f or f.suffix.lower() not in TK.VIDEO:
            continue
        r = subprocess.run(["ffmpeg", "-hide_banner", "-ss", str(a), "-t", str(b - a), "-i", str(f), "-an", "-vf", "scale=160:-2,blackdetect=d=0.05:pix_th=0.03:pic_th=0.99", "-f", "null", "-"], capture_output=True, text=True).stderr
        for x in re.finditer(r"black_start:([\d.]+) black_end:([\d.]+)", r):
            s, e = a + float(x[1]), a + float(x[2])
            if not any(c0 <= s and e <= c1 for c0, c1 in t["gaps"]):
                out.append((t["code"], f, s, e))
    return out


def small(f):
    """already as light as a light copy (make_tiles.py clips): up to 540 px on the short side"""
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0", str(f)], capture_output=True, text=True).stdout
    n = [int(x) for x in re.findall(r"\d+", r)[:2]]
    return len(n) == 2 and min(n) <= 540


def used(folder):
    """prepped footage named in the reel's own files (takes.js, compositions, visuals)"""
    text = "\n".join(f.read_text() for f in folder.glob("*.js*"))
    base = TK.media_dir(text)
    found = {f for f in base.rglob("*") if f.suffix.lower() in make_proxies.VIDEO and "_preview" not in f.parts and f.stem in text} if base and base.exists() else set()
    found |= {ROOT / "public" / m for m in re.findall(r'"([\w./-]+/media/[\w./-]+\.(?:mov|mp4))"', text)}
    return sorted(f for f in found if f.exists() and f.stat().st_size > 1_500_000 and not small(f))


def report(pw, a, comp):
    folder = TK.reel_dir(comp)
    takes = folder and (folder / "takes.js").exists()
    made = [make_proxies.make(f) for f in (used(folder) if folder else []) if make_proxies.stale(f)] if a.fix else []
    if made:
        time.sleep(3)  # Studio notices the new files and reloads
    errors, files, stalls, shown, wall, length, fps = play(pw, a.url, comp, a.play if a.full else 6, not a.full, a.shots)
    rate = shown / wall * 1000 if wall else 0
    originals = sorted({local(f) for f in files if "/_preview/" not in f and local(f).exists()})
    weak = {f: encoding(f) for f in originals}
    lines = [f"error   {e}" for e in errors]
    lines += [f"stall   {ms} ms at {at} s" for at, ms in stalls]
    if rate and rate < 0.85 * min(fps, 60):
        lines.append(f"fps     {rate:.0f} of {fps:.0f} frames per second shown")
    heavy = [f for f in originals if f.stat().st_size > 1_500_000 and (weak[f] or not small(f))]
    lines += [f"heavy   {f.relative_to(ROOT / 'public')}: no light copy{''.join(', ' + w for w in weak[f])}" for f in heavy]
    for code, f, x, y in (black(folder) if takes else []):
        lines.append(f"black   {code} at {x:.2f}-{y:.2f} s of {f.name} → prep_media.py --keep-names --force --only <takes.js> <raw> <media>")
    busy = os.getloadavg()[0] / (os.cpu_count() or 1)
    print(f"{'✗' if lines else '✓'} {comp}  {length:.1f} s, {rate:.0f}/{fps:.0f} fps shown, {len(stalls)} stall(s)" + (f"   (machine busy: load {busy:.1f} per core)" if busy > 1 else ""), flush=True)
    for x in lines:
        print("    " + x, flush=True)
    if not takes:  # a pure JSX reel has none; anything else means the check above didn't happen
        print(f"    note    {'no takes.js in ' + str(folder.relative_to(ROOT)) if folder else 'no source folder found for this id'}: black footage not checked", flush=True)
    return not lines


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("comps", nargs="+")
    p.add_argument("--fix", action="store_true", help="make missing light copies first")
    p.add_argument("--url", default="http://localhost:3000")
    p.add_argument("--play", type=float, default=16.0, help="seconds per piece (max 18)")
    p.add_argument("--full", action="store_true", help="play the whole reel in real time")
    p.add_argument("--shots", help="dir for a screenshot per piece")
    a = p.parse_args()
    a.play = min(a.play, 18)
    _heavy.heavy()  # one heavy job at a time on this machine
    try:
        urllib.request.urlopen(a.url, timeout=5)
    except Exception:
        print(f"✗ Studio not reachable at {a.url} — run `npm start` first", file=sys.stderr)
        return 2
    with sync_playwright() as pw:
        good = sum(bool(report(pw, a, c)) for c in a.comps)
    print(f"{'✓' if good == len(a.comps) else '✗'} {good}/{len(a.comps)} composition(s) play clean in Studio")
    return 0 if good == len(a.comps) else 1


if __name__ == "__main__":
    sys.exit(main())
