#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
MODE="${EXECUTION_MODE:-auto}"
PORT="${LLAMA_PORT:-8080}"
THREADS="${LLAMA_THREADS:-$(nproc)}"
CONFIG_PATH="${AI_TESTING_MODEL_CONFIG:-$ROOT_DIR/configs/model_config.local.json}"
LLAMA_BIN="${LLAMA_SERVER_BIN:-$ROOT_DIR/runtime/llama.cpp/bin/llama-server}"

if [[ "$MODE" == "auto" ]]; then
  if command -v nvidia-smi >/dev/null 2>&1 && nvidia-smi >/dev/null 2>&1; then
    MODE="gpu"
  else
    MODE="cpu"
  fi
fi

if [[ -n "${LLAMA_GPU_LAYERS:-}" ]]; then
  GPU_LAYERS="$LLAMA_GPU_LAYERS"
elif [[ "$MODE" == "gpu" ]]; then
  GPU_LAYERS="35"
else
  GPU_LAYERS="0"
fi

[[ -f "$CONFIG_PATH" ]] || { echo "Missing config: $CONFIG_PATH (run scripts/setup_portable.sh first)" >&2; exit 2; }
[[ -x "$LLAMA_BIN" ]] || { echo "Missing llama-server: $LLAMA_BIN (run scripts/setup_portable.sh first)" >&2; exit 2; }

if curl -fsS "http://127.0.0.1:${PORT}/v1/models" >/dev/null 2>&1; then
  echo "Port ${PORT} already serves a model. Stop the old server before starting this package."
  exit 2
fi

if pgrep -x llama-server >/dev/null 2>&1 || ss -ltn 2>/dev/null | grep -q ":${PORT} "; then
  echo "llama-server or port ${PORT} is already in use."
  exit 2
fi

echo "Starting llama-server (${MODE}, gpu-layers=${GPU_LAYERS}, threads=${THREADS}) on 127.0.0.1:${PORT}..."
cd "$ROOT_DIR/platform"
exec env PYTHONPATH="" bash cli.sh serve \
  --config "$CONFIG_PATH" \
  --binary "$LLAMA_BIN" \
  --gpu-layers "$GPU_LAYERS" \
  --threads "$THREADS"
