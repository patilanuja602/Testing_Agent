# Simplified frontend and generation reliability update

Cumulative update for the exact uploaded GPU-side v0.4.6 candidate and the previously delivered selected-functions update. Do not apply the old patch separately.

## Install
1. Finish or gracefully stop existing platform generation and Streamlit processes; leave llama-server running. The installer refuses to replace source while relevant processes remain.
2. Extract this ZIP.
3. Run `python3 apply_update.py --platform /absolute/path/to/platform` for a read-only source-hash check.
4. Run `python3 apply_update.py --platform /absolute/path/to/platform --apply`.
5. In the platform directory run `bash verify.sh` (expected 127 Phase 2 and 104 integration tests, 231 total). Check the native runtime probe as well.
6. Start Streamlit with the verified local model config. On the GPU machine:
   `AI_TESTING_MODEL_CONFIG="$ROOT/configs/model_config.gpu_8192_fast_demo.json" bash "$ROOT/scripts/start_application.sh"`
   where ROOT is the extracted complete bundle directory. CPU deployments should select their installed CPU configuration instead.

## Interface
- Upload one or more C/C++ source/header files or a project ZIP (preserve nested folder structure by using ZIP). A compilation database inside the upload is automatically considered by the existing compiler adapter. No build scripts from uploads are executed.
- Analyze, inspect the complexity results, select all functions or an inclusive complexity range, choose any combination of Statement, Branch and MC/DC and generate.
- Matching functions are attempted including warning-only rows with verified facts. Unsafe/missing source remains explicitly reported. Unknown CCNs are not invented; All functions includes these rows.
- The UI automatically resolves the local model configuration. It creates empty per-job knowledge manifests if no operator-approved corpus was specified; exploratory source-only candidates are clearly unverified.
- View Excel (worksheet preview), CSV (row preview), JSON and text in-app, then download the original report. Excel and CSV previews are bounded to 200 rows; downloads include all records.
- Progress is read from committed SQLite events; candidates may be in memory until a function finishes. The UI cannot claim uncommitted candidates or measured coverage.
- A Linux OS file lock serializes integration generation across jobs in one installation. Direct external llama.cpp or stand-alone Phase 2 callers and other installations are outside that lock.
- Target/evidence IDs are constrained in the live request schema; case limits, integer type and independent source/oracle checks remain authoritative. Exact prompt token counts are reused within a model session. No coverage criterion is silently dropped.

## Deployment configuration (administrator only)
- `AI_TESTING_MODEL_CONFIG`: existing local model config; fast GPU config is discovered if no explicit configuration is set. The startup script uses its own default unless this environment variable is supplied.
- `AI_TESTING_KNOWLEDGE_ROOT`: optional approved project-specific knowledge directory; project name must match both manifests. No quarantined document is approved automatically.
- `AI_TESTING_PROJECT_NAME`: optional explicit project identifier for the approved corpus.
- `AI_TESTING_BUILD_FLAGS`: authentic compiler flags if not already supplied by the compilation database. No guessed flags.
- `AI_TESTING_RETAINED_WORKER=1`: existing optimized compiler worker.
- The exact bundled `bounded_add.c` can automatically use the already prepared browser-compatible synthetic pilot ONLY if its known local knowledge folder exists and no administrator override is set. It is visibly labeled synthetic; the existing snapshot/oracle checks still apply. No new approvals are fabricated. On a different machine, use the authorized prepare-pilot workflow and operator settings, if needed.
- The authorized review/handoff CLI remains available; the main screen is intentionally limited to Phase 1 and Phase 2.

## Verification and limitations
231 offline regression tests passed on the reconstructed exact uploaded code plus cumulative patch. Frozen Phase 1 and original baseline checksums passed. No live GPU, model weights or native Streamlit/Clang execution were available in this environment, so measured generation speed, actual live JSON grammar and browser rendering require destination-machine verification. No claim of industrial accuracy, complete coverage or executed tests is made. This installer preserves existing run files, model, knowledge and configurations; rollback copies are placed under demo_backup_evidence.
