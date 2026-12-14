#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
PORT="${STREAMLIT_SERVER_PORT:-8504}"
CONFIG_PATH="${AI_TESTING_MODEL_CONFIG:-$ROOT_DIR/configs/model_config.local.json}"
PY="$ROOT_DIR/platform/.venv/bin/python"

[[ -x "$PY" ]] || { echo "Missing .venv at $PY (run scripts/setup_portable.sh first)" >&2; exit 2; }
[[ -f "$CONFIG_PATH" ]] || { echo "Missing config: $CONFIG_PATH (run scripts/setup_portable.sh first)" >&2; exit 2; }

if curl -fsS "http://127.0.0.1:${PORT}" >/dev/null 2>&1; then
  echo "Port ${PORT} already serves an application. Stop the old instance before starting this package."
  exit 2
fi

echo "Starting AI Testing Platform — cumulative simplified frontend on http://127.0.0.1:${PORT}..."
cd "$ROOT_DIR/platform"
export PYTHONPATH=""
export HF_HUB_OFFLINE=1
export TRANSFORMERS_OFFLINE=1
export AI_TESTING_RETAINED_WORKER="${AI_TESTING_RETAINED_WORKER:-1}"
export AI_TESTING_MODEL_CONFIG="$CONFIG_PATH"
exec "$PY" -m streamlit run app.py \
  --server.address 127.0.0.1 \
  --server.port "$PORT" \
  --browser.gatherUsageStats false
