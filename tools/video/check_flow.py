#!/usr/bin/env python3
"""check_flow.py — does the talk still flow? Finds cuts inside a phrase and pauses left open.

  tools/video/check_flow.py <takes.js> --transcripts <clip>/transcripts.json [--order H1,A1,D1] [--gap 0.3] [--skip CODE,CODE]

check_cuts.py proves that no syllable is clipped; a cut can pass it and still sound wrong. This one reports:
  end     the take stops while the speaker goes on: the next word starts < 0.25 s after the last one played
          (they stopped the sentence for us, the voice stays up). Fine only when the next take in --order goes on from there.
  air     less than 0.12 s of quiet after the last sound of a take that ends a phrase: the picture jumps on the last syllable
  start   the take starts < 0.12 s after a word that isn't played (a fragment of a longer sentence)
  gap     a quiet stretch >= --gap s left inside a take («και … τα χιονοδρομικά»): close it with `trims`, keep ~0.15 s
          (~0.3 s after a full stop)
  jump    a trim that drops words (not just quiet): listen that both sides still make one sentence
Quiet is measured in the sound (22 dB under the take's loud level); words come from the forced-aligned transcript.
Exit 1 if there is anything to look at. It reports, it never edits.
"""
import _venv  # noqa: F401
import argparse, json, re, subprocess, sys
from pathlib import Path
import numpy as np


def pairs(row, key):
    m = re.search(key + r":\s*\[((?:\s*\[[^\]]*\]\s*,?)*)\s*\]", row)
    return [tuple(map(float, p)) for p in re.findall(r"\[\s*([\d.]+)\s*,\s*([\d.]+)\s*\]", m[1])] if m else []


def level(path):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-map", "0:a:0", "-ac", "1", "-ar", "16000", "-f", "s16le", "-"], capture_output=True).stdout
    x = np.frombuffer(raw, np.int16).astype(float)
    return 20 * np.log10((np.sqrt(np.mean(x[: len(x) // 160 * 160].reshape(-1, 160) ** 2, axis=1)) + 1) / 32768)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("takes", type=Path)
    ap.add_argument("--transcripts", type=Path, required=True)
    ap.add_argument("--order", default="", help="codes as played (default: every take)")
    ap.add_argument("--skip", default="", help="codes not to judge (another voice, music)")
    ap.add_argument("--gap", type=float, default=0.3)
    a = ap.parse_args()
    data = json.loads(a.transcripts.read_text())
    clip = a.transcripts.parent
    takes = {}
    for line in a.takes.read_text().splitlines():
        m = re.match(r"\s*(\w+): \{ src: \"([^\"]+)\", from: ([\d.]+), to: ([\d.]+)(.*?)\}", line)
        if m and "volume: 0," not in line:
            takes[m[1]] = (m[2], float(m[3]), float(m[4]), sorted(pairs(line, "trims") + pairs(line, "cuts")))
    order = [c for c in a.order.split(",") if c] or list(takes)
    skip = set(a.skip.split(","))
    levels, bad = {}, 0
    for i, code in enumerate(order):
        if code not in takes or code in skip:
            continue
        src, t0, t1, cuts = takes[code]
        key = next((k for k in data if Path(k).stem == src), None)
        media = next((p for d in ("media", "raw") for p in sorted((clip / d).glob(src + ".*"))), None)
        if key is None or media is None:
            print(f"?  {code}: no transcript or media for {src}")
            continue
        if src not in levels:
            levels[src] = level(media)
        words = data[key]["words"]
        played = [w for w in words if t0 <= (w["s"] + w["e"]) / 2 <= t1]
        if not played:
            print(f"?  {code}: no words in {t0}-{t1}")
            continue
        notes = []
        after = next((w for w in words if w["s"] >= played[-1]["s"] and w not in played), None)
        before = next((w for w in reversed(words) if w["e"] <= played[0]["e"] and w not in played), None)
        nxt = takes.get(order[i + 1]) if i + 1 < len(order) else None
        prv = takes.get(order[i - 1]) if i else None
        goes_on = nxt and nxt[0] == src and abs(nxt[1] - t1) < 0.12
        came_from = prv and prv[0] == src and abs(prv[2] - t0) < 0.12
        if after and not goes_on and after["s"] - played[-1]["e"] < 0.25:
            notes.append(f"end    stops at «{played[-1]['w']}» but the voice goes on: «{after['w']}» {after['s'] - played[-1]['e']:.2f} s later")
        if before and not came_from and played[0]["s"] - before["e"] < 0.12:
            notes.append(f"start  «{played[0]['w']}» comes right after an unplayed «{before['w']}»")
        seg = levels[src][int(t0 * 100): int(t1 * 100)]
        quiet = seg < np.percentile(seg, 85) - 22
        loud = np.where(~quiet)[0]
        tail = (len(seg) - 1 - loud[-1]) / 100
        if not goes_on and tail < 0.12:
            notes.append(f"air    {tail:.2f} s of quiet after the last sound")
        for x, y in cuts:
            lost = [w["w"] for w in words if x <= (w["s"] + w["e"]) / 2 <= y]
            if lost:
                notes.append(f"jump   {x}-{y} drops «{' '.join(lost)}»")
        live = np.ones(len(seg), bool)
        for x, y in cuts:
            live[max(0, round((x - t0) * 100)): max(0, round((y - t0) * 100))] = False
        n, run = 0, []
        idx = np.where(live)[0]
        for p in list(idx) + [None]:
            if p is not None and quiet[p]:
                run.append(p)
                continue
            if len(run) >= a.gap * 100 and run[0] > loud[0] and run[-1] < loud[-1]:
                s, e = t0 + run[0] / 100, t0 + (run[-1] + 1) / 100
                w = next((w["w"] for w in reversed(played) if w["s"] < s + 0.05), "")
                notes.append(f"gap    {s:.2f}-{e:.2f} plays {len(run) / 100:.2f} s of quiet after «{w}»")
            run = []
        bad += len(notes)
        print(f"{'✗' if notes else '✓'}  {code} {src} {t0}-{t1}")
        for x in notes:
            print("     " + x)
    print(f"{bad} thing(s) to look at" if bad else "✓ the talk flows")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
