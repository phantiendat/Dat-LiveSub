#!/bin/bash
# Explicit install only. Linux/cloud/Codex workspaces are not deployment targets.
set -euo pipefail
[[ "$(uname -s)" == Darwin && "$(uname -m)" == arm64 ]] || {
  echo "Run on the Apple Silicon Mac, not a remote workspace." >&2; exit 1;
}
ROOT="${DAT_VIENEU_HOME:-$HOME/Library/Application Support/DAT-AI/VieNeu}"
PY="${DAT_PYTHON:-python3.12}"
"$PY" -c 'import sys; assert sys.version_info[:2] == (3,12), "Python 3.12 required"'
mkdir -p "$ROOT"
ROOT="$(cd "$ROOT" && pwd -P)"
case "$ROOT/" in
  "$(cd "$(dirname "$0")/.." && pwd -P)"/*|*/.codex/*|*/workspace/*|*/scratch/*)
    echo "Choose a runtime directory outside the repository and workspace." >&2; exit 1 ;;
esac
# Keep at least 200 GB free with 5 GB headroom for dependencies / model.
FREE="$(df -Pk "$ROOT" | awk 'NR == 2 {print $4}')"
[[ "$FREE" -ge 200195313 ]] || { echo "Need at least 205 GB free before installation." >&2; exit 1; }
VERSION=3.8.7
if [[ -e "$ROOT/venv" ]]; then
  [[ -x "$ROOT/venv/bin/python" ]] || { echo "Existing runtime incomplete; inspect it first." >&2; exit 1; }
  "$ROOT/venv/bin/python" -c "import importlib.metadata as m; assert m.version('vieneu') == '$VERSION', 'Existing runtime version differs; do not overwrite'" || exit 1
else
  "$PY" -m venv "$ROOT/venv"
  "$ROOT/venv/bin/python" -m pip install --disable-pip-version-check "vieneu==$VERSION"
fi
# Install source only; weights use the existing shared Hugging Face cache.
install -m 644 "$(dirname "$0")/service.py" "$ROOT/service.py"
install -m 755 "$(dirname "$0")/run.sh" "$ROOT/run.sh"
printf 'Runtime ready at %s\nStart explicitly: "%s/run.sh"\n' "$ROOT" "$ROOT"
