# Project Status Summary (2026-12-10)

## Verified Capabilities
- **Platform Release:** `AI_Testing_Platform_Integrated_v0.4.6`
  - `SHA256SUMS.txt`: Verified OK
  - Automated regression suite (`verify.sh`): **203 tests passed** (`119` Phase 2 + `84` Integration/UI/Retained-worker), `0` failed.
  - Phase 1 baseline suite (`v0.4.5` `--full`): `480 passed, 6 skipped`.
- **Phase 1 Native Benchmark (`libmodbus_configured.zip`, 121 functions):**
  - `PASS_BASELINE_EQUIVALENCE` (100% CCN & metadata parity across all 121 functions).
  - Preview (`--progressive --fast-display`): **`9.01 s`–`10.97 s`** (`2.20×` faster than baseline `19.79 s`).
  - Retained-TU worker repeat selection: **`0.48 s`–`0.49 s`** (zero repeated compiler opens).
- **Phase 2 Compact Prompt Optimization (`v0.4.6`):**
  - `compute_meta_length_after_function`: fixed prompt reduced from **`5,626` → `3,991` tokens (`-29.1%`)**; max initial batch reduced from **`5,889` → `4,254` tokens (`-27.8%`)**.
  - Minimum context for `compute_meta_length_after_function` with `max_output=1200`: **`5,486` tokens** → **`8192` context** required.
- **Controlled CPU Inference Benchmark (`v0.4.6`, `8192` context, `max_tokens=32`):**
  - Prompt prefill (`4,037` tokens): `1,018.28 s` (**`3.965 tok/s`**).
  - Output decode (`32` tokens): `44.33 s` (**`0.699 tok/s`**).
  - **Key Bottleneck:** On CPU-only hardware (15 GiB RAM, 2 GiB swap), full `500–800`-token test generation on `4,037`-token prompts hits the `1800 s` HTTP timeout. Migrating to an **NVIDIA CUDA GPU** resolves this inference speed bottleneck.

## Pending Work on Destination GPU Machine
1. Build CUDA-enabled `llama-server` (`-DGGML_CUDA=ON`) and verify `/health`, `/props`, and `probe-model` on the GPU host.
2. Re-run `libmodbus` CCN=12 (`compute_meta_length_after_function`) generation on GPU and verify candidate test-case quality and oracle checks.
3. Configure approved project-specific knowledge/oracles (do not auto-approve `quarantine/`).
4. Complete Phase 3 integration (compiler harness/stubbing/execution/coverage) in a subsequent phase.
