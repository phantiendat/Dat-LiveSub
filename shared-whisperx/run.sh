#!/bin/bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd -P)"
export HF_HOME="${HF_HOME:-$HOME/.cache/huggingface}"
export HF_HUB_DISABLE_TELEMETRY=1
export HF_HUB_OFFLINE="${HF_HUB_OFFLINE:-1}"
exec "$ROOT/venv/bin/python" "$ROOT/service.py" --port "${DAT_WHISPERX_PORT:-18767}" --threads "${DAT_WHISPERX_THREADS:-4}"
