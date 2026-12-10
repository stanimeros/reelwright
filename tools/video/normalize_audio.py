#!/usr/bin/env python3
"""
normalize_audio.py — two-pass EBU R128 loudness normalization of a file's
audio (video stream copied untouched). Two uses:
  * source takes (default -20 LUFS / -3 dBTP) so takes recorded at different
    mic distance/gain match when cut together;
  * a finished export for social (render.py does it → -14 LUFS / -1.5 dBTP,
    what IG/TikTok/Meta play at; check_export.py warns outside -17…-11).

  tools/video/normalize_audio.py <file> [--lufs -14] [--tp -1.5] [--no-backup]

Pass 1 measures, pass 2 applies linear gain with the measured values (single
pass loudnorm undershoots by 2-3 LU on short clips). Backs up the original
once as <name>.pre_normalize.<ext> unless --no-backup; with a backup present
every run re-normalizes from it (idempotent).
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _venv  # noqa: E402,F401


def measure(src, lufs, tp, lra):
    err = subprocess.run(
        ["ffmpeg", "-nostdin", "-hide_banner", "-i", str(src), "-vn",
         "-af", f"loudnorm=I={lufs}:TP={tp}:LRA={lra}:print_format=json", "-f", "null", "-"],
        capture_output=True, text=True).stderr
    m = re.search(r"^\{.*?^\}", err, re.S | re.M)
    if not m:
        raise SystemExit(f"Error: loudness measurement failed on {src}")
    return json.loads(m.group(0))


def normalize(file, lufs=-20.0, tp=-3.0, lra=11.0, backup=True):
    """Normalize `file` in place; returns (measured input LUFS, backup path or None)."""
    file = Path(file)
    if not file.is_file():
        raise SystemExit(f"Error: {file} not found")
    src, bak = file, None
    if backup:
        bak = file.with_name(f"{file.stem}.pre_normalize{file.suffix}")
        if not bak.exists():
            shutil.copy2(file, bak)
        src = bak
    m = measure(src, lufs, tp, lra)
    tmp = file.with_name(f"{file.stem}.normalized{file.suffix}")
    af = (f"loudnorm=I={lufs}:TP={tp}:LRA={lra}:measured_I={m['input_i']}:measured_TP={m['input_tp']}"
          f":measured_LRA={m['input_lra']}:measured_thresh={m['input_thresh']}:offset={m['target_offset']}:linear=true")
    r = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(src), "-af", af,
                        "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-movflags", "+faststart", str(tmp)])
    if r.returncode != 0 or not tmp.exists() or tmp.stat().st_size == 0:
        tmp.unlink(missing_ok=True)
        raise SystemExit(f"Error: ffmpeg failed on {file}")
    os.replace(tmp, file)
    print(f"✓ Audio {m['input_i']} → {lufs:g} LUFS (TP ≤ {tp:g}) → {file}" + (f" (original: {bak})" if bak else ""))
    return float(m["input_i"]), bak


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("file", type=Path, help="media file")
    p.add_argument("--lufs", type=float, default=-20, help="integrated target (default -20)")
    p.add_argument("--tp", type=float, default=-3, help="true-peak ceiling dBTP (default -3)")
    p.add_argument("--lra", type=float, default=11, help=argparse.SUPPRESS)
    p.add_argument("--no-backup", action="store_true", help="don't keep <name>.pre_normalize.<ext>")
    a = p.parse_args()
    normalize(a.file, a.lufs, a.tp, a.lra, backup=not a.no_backup)


if __name__ == "__main__":
    main()
