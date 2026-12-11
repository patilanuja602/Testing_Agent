# CPU Setup Guide

Use CPU mode on machines without a supported NVIDIA CUDA GPU.

## 1. Build CPU-only `llama-server`
From the extracted bundle root (using the archived `llama.cpp` source at commit `abca692`):
```bash
LLAMA_SRC="historical_evidence/legacy_model_audit/local_unit_test_evaluator/third_party/llama.cpp"
cmake -S "$LLAMA_SRC" -B /tmp/llama_build_cpu -DBUILD_SHARED_LIBS=OFF -DLLAMA_CURL=OFF
cmake --build /tmp/llama_build_cpu --target llama-server -j"$(nproc)"
mkdir -p runtime/llama.cpp/bin
cp /tmp/llama_build_cpu/bin/llama-server runtime/llama.cpp/bin/llama-server
```

## 2. Configure & Start in CPU Mode
```bash
bash scripts/setup_portable.sh --mode cpu --context 8192
bash scripts/start_model.sh        # uses --gpu-layers 0 --threads $(nproc)
bash scripts/start_application.sh  # http://127.0.0.1:8504
```

## CPU Performance Expectations (Measured on 8-core x86_64, 15 GiB RAM)
- `4,037`-token prompt prefill: `~3.97 tok/s` (`~17 min`)
- Decode at `8192` context: `~0.70 tok/s`
- Use `configs/model_config.cpu_4096.portable.json` for small functions (`<2800` prompt tokens) or `configs/model_config.cpu_8192.portable.json` for larger functions (ensure >= 16 GiB RAM to avoid swap thrashing).
