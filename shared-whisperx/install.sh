#!/bin/bash
# Explicit installation on the owner's Apple Silicon Mac only.
set -euo pipefail
[[ "$(uname -s)" == Darwin && "$(uname -m)" == arm64 ]] || {
  echo "Run on Apple Silicon Mac, not Codex/cloud." >&2; exit 1;
}
ROOT="${DAT_WHISPERX_HOME:-$HOME/Library/Application Support/DAT-AI/WhisperX}"
PY="${DAT_PYTHON:-python3.12}"
"$PY" -c 'import sys; assert sys.version_info[:2] == (3,12), "Python 3.12 required"'
mkdir -p "$ROOT"
ROOT="$(cd "$ROOT" && pwd -P)"
case "$ROOT/" in
  "$(cd "$(dirname "$0")/.." && pwd -P)"/*|*/.codex/*|*/workspace/*|*/scratch/*)
    echo "Choose runtime outside repo and workspace." >&2; exit 1 ;;
esac
# Reserve 200 GB plus 15 GB provisional headroom for deps and weights.
FREE="$(df -Pk "$ROOT" | awk 'NR == 2 {print $4}')"
[[ "$FREE" -ge 209960938 ]] || { echo "Need at least 215 GB free before installation." >&2; exit 1; }
VERSION=3.8.6
if [[ -e "$ROOT/venv" ]]; then
  [[ -x "$ROOT/venv/bin/python" ]] || { echo "Inspect existing runtime first." >&2; exit 1; }
  "$ROOT/venv/bin/python" -c "import importlib.metadata as m; assert m.version('whisperx') == '$VERSION', 'Existing version differs; do not overwrite'" || exit 1
else
  "$PY" -m venv "$ROOT/venv"
  "$ROOT/venv/bin/python" -m pip install --disable-pip-version-check "whisperx==$VERSION"
fi
install -m 644 "$(dirname "$0")/service.py" "$ROOT/service.py"
install -m 755 "$(dirname "$0")/run.sh" "$ROOT/run.sh"
printf 'Runtime installed at %s\nStart explicitly: "%s/run.sh"\n' "$ROOT" "$ROOT"
