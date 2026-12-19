#!/bin/bash
set -euo pipefail
ROOT="$HOME/Library/Application Support/DAT-AI"
HERE="$(cd "$(dirname "$0")" && pwd)"
AGENT="$HOME/Library/LaunchAgents/local.dat-ai.on-demand.plist"
mkdir -p "$ROOT/scripts" "$(dirname "$AGENT")" "$HOME/Library/Logs/DAT-AI"
test -x "$ROOT/services/VieNeu/run.sh"
test -x "$ROOT/services/WhisperX/run.sh"
# Keep the existing model launch scripts, with configurable private ports.
ROOT="$ROOT" /usr/bin/python3 - <<'PY'
import os
from pathlib import Path
root = Path(os.environ["ROOT"])
for name, key, port in [("VieNeu", "DAT_VIENEU_PORT", "18766"), ("WhisperX", "DAT_WHISPERX_PORT", "18767")]:
    p = root / "services" / name / "run.sh"
    s = p.read_text()
    old = "--port " + port
    if old in s:
        backup = p.with_name("run.sh.before-idle")
        if not backup.exists():
            backup.write_text(s)
        p.write_text(s.replace(old, '--port "${' + key + ':-' + port + '}"'))
PY
if launchctl print "gui/$(id -u)/local.dat-ai.on-demand" >/dev/null 2>&1; then
  launchctl bootout "gui/$(id -u)/local.dat-ai.on-demand"
fi
"$ROOT/scripts/dat-ai-stop.sh" vieneu
"$ROOT/scripts/dat-ai-stop.sh" whisperx
cp "$HERE/idle_proxy.py" "$ROOT/scripts/idle_proxy.py"
AGENT="$AGENT" ROOT="$ROOT" /usr/bin/python3 - <<'PY'
import os, plistlib
from pathlib import Path
root = Path(os.environ["ROOT"])
with open(os.environ["AGENT"], "wb") as f:
    plistlib.dump(dict(Label="local.dat-ai.on-demand",
        ProgramArguments=["/usr/bin/python3", "-B", str(root / "scripts/idle_proxy.py")],
        RunAtLoad=True, KeepAlive=True,
        StandardErrorPath=str(Path.home() / "Library/Logs/DAT-AI/on-demand.log")), f)
PY
launchctl bootstrap "gui/$(id -u)" "$AGENT"
