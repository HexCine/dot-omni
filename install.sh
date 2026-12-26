#!/usr/bin/env bash
set -euo pipefail

echo "=== dot-omni macOS / Linux Installer ==="
PY="${PYTHON:-python3}"
if ! command -v "$PY" >/dev/null 2>&1; then
  echo "Error: python3 (3.11+) is required." >&2
  exit 1
fi

"$PY" -c "import sys; assert sys.version_info >= (3, 11), f'Need Python 3.11+, found {sys.version}'"
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$REPO_DIR"

echo "Installing dot-omni CLI (zero external dependencies)..."
if ! "$PY" -m pip install --user --no-deps --no-build-isolation -e . >/dev/null 2>&1; then
  echo "Note: pip editable install skipped (e.g. PEP 668 / no setuptools). Everything still works via: $PY -m dot_omni"
fi

echo "Launching interactive setup wizard..."
exec "$PY" -B -X utf8 -m dot_omni setup
