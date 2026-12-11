# AI Software Testing Platform (v0.4.6 — Phase 1 & Phase 2)

**Status:** Clean, production-ready Phase 2 baseline with simplified Streamlit UI and portable CPU/GPU local inference deployment (`llama.cpp` + `Qwen2.5-Coder-7B-Instruct` Q4_K_M GGUF).  
**Confidentiality:** 100% local execution (`127.0.0.1` loopback only). No external LLM APIs or cloud uploads.

---

## System Architecture

```text
AI_Testing_Platform_Complete_CPU_GPU/
├── README.md                  # Architecture, setup, workflow, and known limitations
├── CPU_SETUP.md               # CPU-only llama.cpp build and runtime guide
├── GPU_SETUP.md               # NVIDIA CUDA llama.cpp build and runtime guide
├── MIGRATION_GUIDE.md         # Step-by-step migration guide
├── PROJECT_STATUS.md          # Verified metrics and benchmark summary
├── installed_requirements.lock# Tested Python 3.10.12 package lock
├── configs/                   # Portable CPU (4096/8192) & GPU (8192/16384) config templates
├── scripts/                   # setup_portable.sh, start_model.sh, start_application.sh
├── models/                    # Local Qwen2.5-Coder-7B-Instruct Q4_K_M GGUF (gitignored) + SHA256SUMS
├── runtime/                   # Local llama.cpp binary (gitignored; built by setup_portable.sh)
├── benchmarks/                # Reference corpus & industrial C/C++ benchmarks
├── documentation/             # Phase 1 & Phase 2 reference documentation (gitignored)
└── platform/                  # Active application (v0.4.6)
    ├── app.py                 # Simplified Streamlit UI (http://127.0.0.1:8504)
    ├── Phase1/                # Frozen Phase 1 Cyclomatic Complexity Analyzer (libclang 18.1.1)
    ├── Phase2/                # Phase 2 RAG + Structured Test-Case Generator & Validator
    ├── integration/           # Unified CLI, job management, retained-TU worker, UI support
    ├── baseline/              # Frozen Phase 1 v5.3.0 baseline archive & SHA256
    ├── tests/                 # Integration, UI, and retained-worker regression tests
    ├── reports/               # Verification and benchmark reports
    ├── setup.sh / verify.sh   # Environment setup and full verification scripts
    └── cli.sh / run.sh        # CLI and Streamlit entrypoints
```

---

## Completed Phases

- **Phase 1 — Cyclomatic Complexity & Source Analysis (Frozen Baseline):**
  - Uses `libclang==18.1.1` for C/C++ AST parsing, cyclomatic complexity (CCN) calculation, and semantic metadata extraction.
  - Progressive preview (`--progressive --fast-display`) and retained-TU worker caching for fast repeat selection.
  - Integrity verified via `platform/PHASE1_FROZEN_SHA256.txt` and `platform/baseline/Phase1_v5.3.0.zip`.
- **Phase 2 — Local RAG & Unit Test-Case Generation (Simplified UI):**
  - Simplified Streamlit workflow (`platform/app.py`): source file/ZIP upload, **Analyze**, CCN results table, **All functions** or **Select complexity range**, **Statement / Branch / MC/DC** coverage selection, **Generate unit test cases**, live progress, generated test-case preview, function-specific failure reasons, and TXT/JSON report downloads.
  - Local `llama.cpp` loopback inference (`127.0.0.1:8080`) with `Qwen2.5-Coder-7B-Instruct-Q4_K_M` GGUF, structured-output validation, and selected-function accountability.

---

## Installation (CPU & GPU)

### Prerequisites
- Ubuntu 22.04+ (`x86_64`), Python `3.10+`, `python3-venv`, `git`, `cmake`, `gcc`/`g++` (`build-essential`).
- For **GPU mode**: NVIDIA driver (`nvidia-smi`) and CUDA Toolkit (`nvcc`) with ≥ 8 GB VRAM.
- Place `qwen2.5-coder-7b-instruct-q4_k_m.gguf` in `models/` and verify `sha256sum -c models/SHA256SUMS.txt`.

### Automated Setup
```bash
# Auto-detect CPU vs NVIDIA GPU (or force --mode cpu / --mode gpu)
bash scripts/setup_portable.sh --mode cpu --context 8192
```
This creates `platform/.venv`, installs dependencies from `platform/requirements.txt` and `platform/requirements-extraction.txt`, builds `runtime/llama.cpp/bin/llama-server` (CPU-only or `-DGGML_CUDA=ON`), and writes `configs/model_config.local.json`.

See [`CPU_SETUP.md`](CPU_SETUP.md) and [`GPU_SETUP.md`](GPU_SETUP.md) for hardware-specific details.

---

## Application Workflow & Verification

1. **Run regression tests:**
   ```bash
   cd platform
   PYTHONPATH="" bash verify.sh --full
   ```
2. **Start local inference server (`http://127.0.0.1:8080`):**
   ```bash
   bash scripts/start_model.sh
   ```
3. **Start simplified Streamlit UI (`http://127.0.0.1:8504`):**
   ```bash
   bash scripts/start_application.sh
   ```
4. **End-to-end UI workflow:** Upload C/C++ source or ZIP → **Analyze** → review CCN table → select **All functions** or **Complexity range** → choose **Statement / Branch / MC/DC** → **Generate unit test cases** → review preview, failure reasons, and download TXT/JSON reports.

---

## Known Limitations

- **CPU Inference Latency & Memory:** On CPU-only laptops (e.g., Intel Core i5-8350U, 15–16 GiB RAM), `Qwen2.5-Coder-7B-Instruct` Q4_K_M at `8192` context uses ~8.1 GiB RSS and decodes at ~0.54–0.70 tok/s; large prompts (`max_output=1200`) can exceed the `1800 s` HTTP timeout. Use NVIDIA CUDA GPU mode for industrial generation workloads.
- **Phase 1 Timing Test on CPU:** `test_many_functions_and_files_are_analysed_quickly_and_completely` (3,040 functions, `< 60 s` threshold) takes ~67 s on i5-8350U CPU while still achieving 100% functional accuracy.
- **Phase 3 Pending:** Automated compiler harness, stubbing, execution, and measured code coverage are planned for Phase 3.
