#!/usr/bin/env bash
# setup_env.sh — (re)create the project venv for tools/video with uv.
#
#   bash tools/video/setup_env.sh            # create if missing/broken, then sync deps
#   bash tools/video/setup_env.sh --recreate # wipe and rebuild
#
# Idempotent: a healthy venv just gets `uv pip install -r requirements.txt`
# (a no-op when satisfied). A venv whose interpreter is gone (e.g. the repo was
# moved/renamed and pyvenv.cfg points at a dead path) is rebuilt.
# This is the one shell script in tools/video (it bootstraps the venv the
# Python tools run under). Also needs on PATH (not installed here):
# ffmpeg/ffprobe, avconvert + sips (macOS),
# claude CLI (caption_reel.py, via _llm.py).
set -euo pipefail
[[ "${1:-}" == -h || "${1:-}" == --help ]] && { sed -n '2,/^set /p' "$0" | sed '$d; s/^# \{0,1\}//'; exit 0; }
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
VENV="$ROOT/.venv"
PYVER="${PYTHON_VERSION:-3.12}"
command -v uv >/dev/null || { echo "error: uv not found (brew install uv)" >&2; exit 1; }

if [[ "${1:-}" == "--recreate" ]] || ! "$VENV/bin/python" -c "import sys" >/dev/null 2>&1; then
  echo "Creating $VENV (python $PYVER)..."
  uv venv --clear --python "$PYVER" "$VENV"
fi
uv pip install --python "$VENV/bin/python" -r "$(dirname "$0")/requirements.txt"
"$VENV/bin/python" -c "import faster_whisper, numpy; print('✓ venv ok: faster-whisper', faster_whisper.__version__, 'numpy', numpy.__version__)"
"$VENV/bin/python" -c "import cv2; print('✓ opencv', cv2.__version__)"
[[ "$(uname)" == Darwin ]] && "$VENV/bin/python" -c "import Vision, Quartz, objc; print('✓ pyobjc Vision/Quartz', objc.__version__)"
"$VENV/bin/python" -m playwright install chromium >/dev/null && echo "✓ playwright chromium"
for bin in ffmpeg ffprobe; do command -v $bin >/dev/null || echo "⚠ $bin not on PATH" >&2; done
