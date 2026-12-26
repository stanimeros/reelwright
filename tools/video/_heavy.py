"""One heavy job at a time on this machine, automatically.

Tools that load a speech model, encode video or start headless Chrome call `heavy()` right after parsing their
arguments. The first one runs; the others wait for their turn and say who they are waiting for. Several agents or
terminals can then start tools freely: five whisper runs at once took 17 GB of swap and froze the laptop (2026-12-26).

  import _heavy
  a = p.parse_args(); _heavy.heavy()

- The lock is an OS file lock held by the process: it is released on exit, crash or kill, never stale.
- Jobs run at low priority (nice 10), so the person using the machine comes first.
- A tool started by a tool that already has the turn runs inside it (REELWRIGHT_HEAVY is inherited), no deadlock.
- Any other heavy command (npx remotion, a long ffmpeg): `tools/video/run_queued.py <command…>`.
"""
import fcntl
import os
import sys
import tempfile
import time
from pathlib import Path

LOCK = Path(tempfile.gettempdir()) / "reelwright-heavy.lock"
_held = None  # keeps the file open = the lock held, until the process ends


def heavy(label=None):
    """Wait for this machine's one heavy slot, then keep it until the process ends."""
    global _held
    if _held or os.environ.get("REELWRIGHT_HEAVY"):
        return
    f = open(LOCK, "a+")
    t0 = time.time()
    told = None
    while True:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except BlockingIOError:
            f.seek(0)
            who = f.read().strip() or "another job"
            if who != told:
                print(f"queue: waiting for {who}", file=sys.stderr, flush=True)
                told = who
            time.sleep(1)
    if told:
        print(f"queue: my turn after {time.time() - t0:.0f} s", file=sys.stderr, flush=True)
    f.truncate(0)
    f.write(f"{label or Path(sys.argv[0]).name} (pid {os.getpid()})")
    f.flush()
    _held = f
    os.environ["REELWRIGHT_HEAVY"] = "1"
    try:
        os.nice(10)
    except OSError:
        pass
