# Migration Guide (Laptop CPU → New CPU or NVIDIA GPU Machine)

## 1. Prerequisites on Destination Machine
- Ubuntu 22.04+ (`x86_64`), Python `3.10+`, `python3-venv`, `git`, `cmake`, `gcc`/`g++` (`build-essential`).
- For **GPU mode**: NVIDIA driver (`nvidia-smi` working), CUDA Toolkit (`nvcc` available), and at least **8 GB+ VRAM** (recommended for Qwen2.5-Coder-7B-Instruct Q4_K_M `4.68 GB` + `8192`/`16384` KV cache).

## 2. Verify Archive Integrity Before Setup
```bash
sha256sum -c models/SHA256SUMS.txt
cd platform && sha256sum -c --quiet SHA256SUMS.txt && cd ..
```

## 3. Run Portable Setup
```bash
bash scripts/setup_portable.sh --mode auto --context 8192
```
What `setup_portable.sh` does:
1. Creates `platform/.venv` and installs `platform/requirements.txt` + `platform/requirements-extraction.txt` (add `--dense` if you also have a local embedding snapshot in `models/embeddings/`).
2. Checks hardware (`nvidia-smi` / `nvcc`) or respects `--mode cpu` / `--mode gpu`.
3. Builds `llama-server` into `runtime/llama.cpp/bin/llama-server` (CPU-only or `-DGGML_CUDA=ON` from `historical_evidence/legacy_model_audit/.../third_party/llama.cpp` or a verified upstream `llama.cpp` checkout at commit `abca692`).
4. Runs `platform/cli.sh configure-model` to bind the destination machine's **absolute** path to `models/qwen2.5-coder-7b-instruct-q4_k_m.gguf` into `configs/model_config.local.json` (preserving all portable templates in `configs/`).

## 4. Verify & Launch
```bash
cd platform
PYTHONPATH="" .venv/bin/python -m integration doctor --require-runtime
PYTHONPATH="" bash verify.sh --full
cd ..
bash scripts/start_model.sh
bash scripts/start_application.sh
```

> **Note:** Quarantined RAG documents under `platform/knowledge_base/quarantine` and `documentation/` remain unapproved. Do not auto-approve them; configure project-specific knowledge and oracles per project.
