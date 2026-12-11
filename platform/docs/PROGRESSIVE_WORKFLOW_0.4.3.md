# v0.4.3 performance candidate — local acceptance

## Status
This is an implemented engineering candidate, not a newly frozen or production-approved Phase 1 release. The original Phase 1 v5.3.0 is retained in `baseline/Phase1_v5.3.0.zip` with its original manifest. The current `Phase1/` contains four modified compiler-adapter/metadata files. The counting convention, counter, compiler configuration exploration, diagnostics reliability rules, source-upload security and user selection semantics are retained. The existing `PHASE1_FROZEN_SHA256.txt` filename is kept for script compatibility; its contents are now candidate integrity hashes, not an assertion of owner release approval. The original manifest is in `baseline/`.

## What changed

- Resolve paths in an analysis-scoped bounded cache (8,192 entries per native open/finalization); clear it between native parses, including errors. Semantic collection shares the same cache rather than a process-global cache. Reuse the token start location instead of resolving it twice.
- The interactive Analyze operation uses `--fast-display --progressive`. It preserves original upload bytes and build database, stages them, computes CCN and inventory via Clang, and skips semantic enrichment. No LLM, embeddings, RAG, Excel or CSV generation runs in this operation. Full CLI analysis remains available without `--progressive`.
- Diagnostics-first recovery: in progressive/selected mode, recover include paths with the native translation unit's diagnostics and finalize only the last usable TU for each configuration. Do not eagerly traverse ASTs for discarded attempts. Each speculative macro configuration is still explored when required by the original policy.
- Clicking a row triggers selected semantic enrichment on demand. Generation enriches only potentially eligible selected identities (file/language/signature), including every configuration for those identities. Full function inventory is kept for dependency resolution. First enrichment replays the original compiler input in a separate job, comparing file hashes, inventory, CCN, warnings and configuration. Repeated identical selections reuse a verified materialization; no native cursor persists across worker lifetimes.
- Explicitly label preview JSON as `DEFERRED_PREVIEW`; direct Phase 2 ingestion rejects preview rows. Materializations keep all rows to preserve selection and coverage accounting. Unenriched rows retain unavailable metadata, not invented empty facts.
- Readiness preview distinguishes blocked source facts from metadata still to collect. The generation button is disabled if no source rows can proceed. Actual preflight evidence is saved under `runs/<job>/preflight_attempts/` and displayed if the request reaches preflight. Source warnings and configuration ambiguity remain hard blockers. Behavioral evidence gaps remain review-only; no new ingestion authorization is granted.
- Original source snapshots, report hashes, and selected-generation coverage rules are retained. New generation identity binds the materialized report digest, so old v0.4.2 generation directories remain preserved but are not automatically resumed by this candidate.

## Trade-offs and outstanding risks

The first row inspection or selected-generation materialization repeats Clang analysis; no long-lived native cache is used because its cursor ownership, memory consumption and cross-session invalidation require native profiling and validation. This reduces first-table latency but does not guarantee lower total time if all functions are enriched. A large selection may need a complete semantic replay. Uploaded source and build database are hashed; the external host toolchain and headers are not exhaustively content-addressed, so use a stable environment and reanalyze after changes. Warnings (including undefined platform macros) remain conservative rather than being waived. Header recovery cannot manufacture missing definitions. No promise of exhaustive configuration coverage, achieved MC/DC, or >95% test accuracy is made.

## Install without Gemini or model downloads

Prefer the small v0.4.3 updater over replacing a working v0.4.2 directory. Stop Streamlit using Ctrl+C in its terminal; leave the existing healthy llama-server alone. From the project root:

```bash
python3 "$HOME/Downloads/AI_Testing_Performance_Update_v0.4.3/apply_update.py" "$PWD"
bash verify.sh
bash verify.sh --full
```

The first command refuses local source conflicts; original modified files are backed up. The existing `.venv`, `runs`, weights, local settings and corpus are not overwritten. No dependency change is required by the update. Full verification needs the original pinned libclang and Streamlit environment; the suite may execute shipped trusted regression fixtures only. No uploaded production source is executed. Do not treat any native failure as a pass.

## Native timing and accuracy benchmark (required before production)

The user's audit describes `/tmp/libmodbus_configured.zip`, but the uploaded `libmodbus.zip` contains only the unconfigured source subset. It lacks generated `config.h`, `src/modbus-version.h`, and `compile_commands.json`. Use the actual configured archive previously made locally. Preserve it outside `/tmp`:

```bash
cp /tmp/libmodbus_configured.zip "$HOME/industrial_cpp_benchmark/source_inputs/"
unzip -l "$HOME/industrial_cpp_benchmark/source_inputs/libmodbus_configured.zip"
```

If the temporary file is gone, recreate it from the original official repository using the recorded audit procedure; do not fabricate headers. The benchmark runner compares the original preserved Phase 1 against the candidate full mode, fast preview, and top-five selected semantic materialization. It executes each run in a fresh Python process using the same native libclang. It records compiler opens, AST inventories, semantic function visits, peak RSS, stage timings, total process wall time and exact function/metadata parity. The `--configured-libmodbus` switch additionally checks the historical 121 known CCNs and six audited high-value functions.

```bash
.venv/bin/python scripts/benchmark_phase1.py \
  "$HOME/industrial_cpp_benchmark/source_inputs/libmodbus_configured.zip" \
  --configured-libmodbus --language C --repeat 3 --top 5 \
  --output "reports/libmodbus_native_$(date +%Y%m%d_%H%M%S).json"
```

For a raw single-file test, omit `--configured-libmodbus` and pass the original `modbus.c`. Unknown values must remain unknown; raw and configured CCNs need not match. This test checks baseline equivalence, not absolute mathematical correctness. Inspect the output for `PASS_BASELINE_EQUIVALENCE`, measured median preview speedup, full metadata and selected metadata parity. Do not ship on `FAIL_OR_BLOCKED`. Repeated-process trials do not control OS filesystem cache. Repeat with Qwen running and stopped if measuring memory effects. A target under 2 seconds remains a target, not a measured result.

Finally launch the UI with the existing working local model configuration:

```bash
PYTHONPATH="" STREAMLIT_SERVER_PORT=8503 \
AI_TESTING_MODEL_CONFIG="$PWD/runs/056f3e0d430b4e69881535735cadc86f/knowledge/config.local.json" \
bash run.sh
```

The example path above is the user's prior locally configured pilot path; use it only if still present. Its knowledge approval is pilot-specific, not permission to reuse its requirements for industrial projects. Supply separately authorized project knowledge in the settings. Before generation, check eligible/blocked counts and full preflight. Actual test-case generation and accuracy remain separate acceptance tasks.
