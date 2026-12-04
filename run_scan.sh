#!/usr/bin/env bash
# run_scan.sh — run the video-lib scanner inside a local virtual environment.
#
# Usage:
#   bash run_scan.sh --folder /path/to/videos [EXTRA_ARGS...]
#
# Additional CLI flags are passed straight through to the scanner, e.g.:
#   bash run_scan.sh --folder media_lib --recursive --verbose
#   bash run_scan.sh --folder media_lib --model llava:13b --whisper-model small

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV_DIR="$SCRIPT_DIR/.venv"

# ── ensure a virtual environment exists ──────────────────────────────────────
if [[ ! -f "$VENV_DIR/bin/activate" ]]; then
  echo "▶ Creating virtual environment at $VENV_DIR ..."
  python3 -m venv "$VENV_DIR"
fi

# ── activate ──────────────────────────────────────────────────────────────────
# shellcheck source=/dev/null
source "$VENV_DIR/bin/activate"

# ── install / sync dependencies when needed ──────────────────────────────────
MARKER="$VENV_DIR/.installed"
PYPROJECT="$SCRIPT_DIR/pyproject.toml"

if [[ ! -f "$MARKER" || "$PYPROJECT" -nt "$MARKER" ]]; then
  echo "▶ Installing dependencies (pip install -e .) ..."
  pip install --quiet -e "$SCRIPT_DIR"
  touch "$MARKER"
fi

# ── validate that a --folder argument was supplied ───────────────────────────
if [[ $# -eq 0 ]]; then
  echo "Usage: bash run_scan.sh --folder <path> [EXTRA_ARGS...]" >&2
  exit 1
fi

# ── run ───────────────────────────────────────────────────────────────────────
GOOGLE_API_KEY="${GOOGLE_API_KEY:-AIzaSyB_OIVe45gmLwhrUkfVanCYoW06ZmBk40s}"
export GOOGLE_API_KEY

DEFAULT_ARGS=(--vision-backend google --model gemini-3.1-flash-lite)

echo "▶ Starting scanner: scan ${DEFAULT_ARGS[*]} $*"
echo ""
exec scan "${DEFAULT_ARGS[@]}" "$@"
