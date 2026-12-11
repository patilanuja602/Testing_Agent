# NVIDIA GPU (CUDA) Setup Guide

> **Important:** GPU execution has **not** been tested on the source laptop (which had no GPU). You must build `llama-server` with CUDA on the destination GPU machine and verify it locally.

## 1. Check Destination GPU & CUDA Toolkit
```bash
nvidia-smi
nvcc --version
```
Ensure NVIDIA driver + CUDA Toolkit (`11.8` or `12.x`) + `cmake` + `build-essential` are installed.

## 2. Build CUDA-Enabled `llama-server`
From the extracted bundle root:
```bash
LLAMA_SRC="historical_evidence/legacy_model_audit/local_unit_test_evaluator/third_party/llama.cpp"
cmake -S "$LLAMA_SRC" -B /tmp/llama_build_cuda -DGGML_CUDA=ON -DBUILD_SHARED_LIBS=OFF -DLLAMA_CURL=OFF
cmake --build /tmp/llama_build_cuda --target llama-server -j"$(nproc)"
mkdir -p runtime/llama.cpp/bin
cp /tmp/llama_build_cuda/bin/llama-server runtime/llama.cpp/bin/llama-server
```
*(If your CUDA build uses shared CUDA libraries, ensure `libcudart`/`libcublas` are on `LD_LIBRARY_PATH`.)*

## 3. Configure & Start in GPU Mode
```bash
bash scripts/setup_portable.sh --mode gpu --context 8192   # or --context 16384 if VRAM >= 10 GB
bash scripts/start_model.sh                                # auto-detects nvidia-smi & uses --gpu-layers 35
bash scripts/start_application.sh                          # http://127.0.0.1:8504
```
You can override GPU layer offloading anytime via `LLAMA_GPU_LAYERS=35` (or `99` to offload all layers) and `EXECUTION_MODE=gpu`.

## 4. Verify GPU Inference
```bash
curl -fsS http://127.0.0.1:8080/props | python3 -c "import sys,json; print(json.load(sys.stdin).get('default_generation_settings',{}).get('n_ctx'))"
cd platform && PYTHONPATH="" bash cli.sh probe-model --config ../configs/model_config.local.json --output ../probe_gpu.json
```
