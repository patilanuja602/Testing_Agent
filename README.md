# AI Testing Platform — cumulative simplified frontend + selected-function reliability update
This clean bundle combines the uploaded v0.4.6 base and the entire supplied cumulative frontend patch. No old application merge is needed. Model weights and machine-specific binaries/venv are intentionally omitted. The application retains its upstream version identifier; the screen caption is **C/C++ source analysis and AI-assisted unit test design**.

## Fresh deployment (Ubuntu)
1. Finish active generations and stop old Streamlit and llama-server processes gracefully. Keep the old workspace as rollback until the new installation works. Extract this ZIP into a NEW directory, then enter it.
2. Copy the existing verified model into `models/qwen2.5-coder-7b-instruct-q4_k_m.gguf`. Check with `sha256sum -c models/SHA256SUMS.txt` from the bundle root.
3. Install Python 3.10+, python3-venv, CMake, git, build-essential and curl if missing. GPU requires compatible NVIDIA driver and CUDA Toolkit. Python dependencies are installed by the setup script (package access or preinstalled wheels required).
4. From the bundle root, run ONE of:
   - CPU: `bash scripts/setup_portable.sh --mode cpu --context 8192`
   - NVIDIA GPU: `bash scripts/setup_portable.sh --mode gpu --context 8192`
5. Verify: `cd platform && bash verify.sh --full && cd ..`. For quick offline regression verification omit --full.
6. Terminal A (bundle root): `EXECUTION_MODE=cpu bash scripts/start_model.sh` (use gpu instead on the GPU machine). Wait for `curl -fsS http://127.0.0.1:8080/health` to return OK. Terminal B (same bundle root): `bash scripts/start_application.sh`.
7. Open http://127.0.0.1:8504. The four sections are Upload source code, Analysis results, Generate test cases, Test case results. No manual RAG configuration form in the tester UI. If a port is occupied the scripts now fail instead of silently reusing an old service.

## Knowledge and accuracy
The default retrieval is lexical BM25, not dense embeddings. For normal approved evidence, set AI_TESTING_KNOWLEDGE_ROOT and AI_TESTING_PROJECT_NAME to your approved project-specific corpus/oracle manifests; optionally set AI_TESTING_BUILD_FLAGS to genuine compiler flags. Without approved evidence the simplified UI creates empty per-job manifests for exploratory source-based generation, NOT verified expectations. Quarantined documents are retained but not approved. No synthetic approvals are used as production evidence. The exact original cumulative patch is applied, including scoped output grammar, source/target/evidence validation, prompt count caching, committed SQLite progress, and selection enforcement. Coverage remains a design target until Phase 3 executes tests.

## What was verified here
127 Phase 2 + 104 integration tests passed; frozen Phase 1 and baseline integrity passed; all four portable config templates parse. See verification/ for fresh logs. The five patch preimage mismatches were resolved by comparing the actual code differences and taking the cumulative replacement code; pilot CLI signature was reconciled to honor its threshold argument. The portable setup templates and startup guards were corrected. Historical run archives and duplicate release ZIPs were omitted; retained platform reports are historical v0.4.6 evidence, not fresh inference results. The llama.cpp source checkout at abca692 is retained under historical_evidence because the existing setup script builds from it.
No GGUF, CUDA device, CMake, native Clang or Streamlit runtime was available here, so real model generation, native full Phase 1 performance, browser rendering, and GPU speed/accuracy are NOT newly verified. CPU generation may still time out. Do not delete the old workspace until the new runtime and actual generated candidates pass destination acceptance.

## Accuracy audit candidate
See ACCURACY_AUDIT.md and verification/accuracy_* for the latest corrections, 237 passing offline tests, and live benchmark procedure. Earlier 231-test figures describe the original combined baseline.
