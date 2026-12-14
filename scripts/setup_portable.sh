#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT_DIR"

MODE="auto"
CONTEXT=""
DENSE=0

while (( $# )); do
  case "$1" in
    --mode) MODE="${2:-auto}"; shift 2 ;;
    --context) CONTEXT="${2:-}"; shift 2 ;;
    --dense) DENSE=1; shift ;;
    *) echo "Usage: $0 [--mode auto|cpu|gpu] [--context 4096|8192|16384] [--dense]" >&2; exit 2 ;;
  esac
done

if [[ "$MODE" == "auto" ]]; then
  if command -v nvidia-smi >/dev/null 2>&1 && nvidia-smi >/dev/null 2>&1; then
    MODE="gpu"
  else
    MODE="cpu"
  fi
fi

if [[ -z "$CONTEXT" ]]; then
  CONTEXT="8192"
fi

echo "=== Portable Setup: mode=${MODE}, context=${CONTEXT} ==="

# 1. Verify GGUF
GGUF="$ROOT_DIR/models/qwen2.5-coder-7b-instruct-q4_k_m.gguf"
[[ -f "$GGUF" ]] || { echo "Missing GGUF: $GGUF" >&2; exit 2; }

# 2. Setup Python venv inside platform/
cd "$ROOT_DIR/platform"
if [[ ! -x ".venv/bin/python" ]]; then
  if (( DENSE )); then
    PYTHONPATH="" bash setup.sh --dense
  else
    PYTHONPATH="" bash setup.sh
  fi
fi

# 3. Build llama-server if missing
LLAMA_BIN="$ROOT_DIR/runtime/llama.cpp/bin/llama-server"
LLAMA_SRC="$ROOT_DIR/historical_evidence/legacy_model_audit/local_unit_test_evaluator/third_party/llama.cpp"
MODE_FILE="$ROOT_DIR/runtime/llama.cpp/build-mode.txt"
if [[ ! -x "$LLAMA_BIN" || ! -f "$MODE_FILE" || "$(cat "$MODE_FILE")" != "$MODE" ]]; then
  echo "Building llama-server (${MODE})..."
  BUILD_DIR="$ROOT_DIR/runtime/build_${MODE}"
  CMAKE_FLAGS=(-DBUILD_SHARED_LIBS=OFF -DLLAMA_CURL=OFF)
  if [[ "$MODE" == "gpu" ]]; then
    CMAKE_FLAGS+=(-DGGML_CUDA=ON)
  fi
  cmake -S "$LLAMA_SRC" -B "$BUILD_DIR" "${CMAKE_FLAGS[@]}"
  cmake --build "$BUILD_DIR" --target llama-server -j"$(nproc)"
  mkdir -p "$ROOT_DIR/runtime/llama.cpp/bin"
  cp "$BUILD_DIR/bin/llama-server" "$LLAMA_BIN"
  chmod +x "$LLAMA_BIN"
  printf "%s\n" "$MODE" > "$MODE_FILE"
fi

# 4. Bind local model_config.local.json
if [[ "$MODE" == "gpu" ]]; then
  TPL="$ROOT_DIR/configs/model_config.gpu_${CONTEXT}.portable.json"
  TIMEOUT=600
else
  TPL="$ROOT_DIR/configs/model_config.cpu_${CONTEXT}.portable.json"
  TIMEOUT=1800
fi
[[ -f "$TPL" ]] || TPL="$ROOT_DIR/platform/Phase2/config/local_config.template.json"

OUT_CFG="$ROOT_DIR/configs/model_config.local.json"
rm -f "$OUT_CFG"
PYTHONPATH="" bash cli.sh configure-model \
  --config "$TPL" \
  --output "$OUT_CFG" \
  --gguf "$GGUF" \
  --expected-sha256 "509287f78cb4d4cf6b3843734733b914b2c158e43e22a7f4bf5e963800894d3c" \
  --context "$CONTEXT" \
  --max-output 1200 \
  --port 8080 \
  --timeout "$TIMEOUT" \
  --authorization "PORTABLE_LOCAL_SETUP_${MODE^^}_CTX${CONTEXT}"

echo "Setup complete. Config written to $OUT_CFG"
