#!/usr/bin/env bash
# Opens TuanKiet x VieNeu. Installs the libraries the first time only.
set -euo pipefail
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
    command -v uv >/dev/null || { echo "Cần cài uv trước: https://docs.astral.sh/uv/"; exit 1; }
    if command -v nvidia-smi >/dev/null; then uv sync --extra cuda --extra finetune; else uv sync; fi
fi
exec .venv/bin/python -m apps.studio
