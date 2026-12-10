"""Make every tools/video python script run under the project venv.

`import _venv` as the first import of a script that needs third-party deps
(numpy, faster-whisper, opencv). If the current interpreter is not the
project's .venv python, the script re-executes itself under it, so
`python3 tools/video/x.py` and `./tools/video/x.py` both work even though the
system python has none of the deps. Missing venv → clear hint, exit 1.
"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
VENV_PY = ROOT / ".venv" / "bin" / "python"


def _in_venv() -> bool:
    try:
        return Path(sys.prefix).resolve() == (ROOT / ".venv").resolve()
    except OSError:
        return False


if not _in_venv() and not os.environ.get("VIDEO_TOOLS_NO_REEXEC"):
    if VENV_PY.exists():
        os.environ["VIDEO_TOOLS_NO_REEXEC"] = "1"  # never loop
        os.execv(str(VENV_PY), [str(VENV_PY), *sys.argv])
    sys.exit(f"error: project venv missing ({VENV_PY}). Run: bash tools/video/setup_env.sh")
