#!/usr/bin/env python3
"""Run any heavy command in the machine's one-at-a-time queue (see _heavy.py).

  tools/video/run_queued.py <command…>
  tools/video/run_queued.py npx remotion still src/index.jsx <id> out.png --frame=30

The heavy tools in tools/video queue themselves; this is only for commands that are not one of them. Waits for its
turn, runs the command at low priority, and exits with the command's exit code.
"""
import subprocess
import sys
from pathlib import Path

import _heavy


def main():
    cmd = sys.argv[1:]
    if not cmd or cmd[0] in ("-h", "--help"):
        print(__doc__)
        return 0 if cmd else 2
    _heavy.heavy(Path(cmd[0]).name + (f" {Path(cmd[1]).name}" if len(cmd) > 1 else ""))
    try:
        return subprocess.run(cmd).returncode
    except FileNotFoundError:
        print(f"error: command not found: {cmd[0]}", file=sys.stderr)
        return 127


if __name__ == "__main__":
    sys.exit(main())
