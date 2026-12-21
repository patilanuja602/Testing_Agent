# Rollback Snapshot (`snapshot-pre-all-functions-fix-2026-12-21`)

## Known Limitation
- **All-functions size error:** Selecting `All functions` on large source+header bundles (e.g., `1,000+` functions) can exceed the Phase 1 export/selection size bound (`MAX_BYTES`) or hit size/scope errors during materialization. Use `Complexity range` together with `Function scope` on large bundles until the follow-up fix is implemented.

## Excluded Runtime Assets & Backup Locations
The following workstation-specific or large binary assets are intentionally excluded from Git and backed up outside the checkout under the sibling `assets/` directory:
- **Model weights:** `assets/models/qwen2.5-coder-7b-instruct-q4_k_m.gguf` (plus `SHA256SUMS.txt`)
- **CUDA inference runtime:** `assets/runtime/llama.cpp/`
- **Frozen Phase 1 baseline & fixtures:** `assets/phase1_fixtures/baseline/Phase1_v5.3.0.zip` and `assets/phase1_fixtures/Phase1/`
- **Quarantined / reference knowledge:** `assets/knowledge/quarantine/` (with `QUARANTINE_INVENTORY.json`)
- **Local workstation configs:** `configs/model_config.local.json`, `configs/multi_tick_manifest.json`, `configs/multi_tick_manifest_variant.json`, `configs/multi_tick_manifest_empty.json` (use `configs/multi_tick_manifest.template.json` as a shareable starting point)
- **Virtual environment & run artifacts:** `platform/.venv/` and `platform/runs/`

## Restore Procedure (From a Clean Tag Checkout)
1. Recreate the Python environment: `bash scripts/setup_portable.sh --mode gpu --context 8192`
2. Link or copy `assets/models/qwen2.5-coder-7b-instruct-q4_k_m.gguf` to `models/` (or set its absolute path in `configs/model_config.local.json`), and link `assets/runtime/llama.cpp` if reusing the prebuilt CUDA server.
3. Restore `assets/phase1_fixtures/baseline/` to `platform/baseline/` and `assets/phase1_fixtures/Phase1/` fixtures to `platform/Phase1/` so `bash platform/verify.sh` passes frozen Phase 1 integrity.
4. Create `configs/model_config.local.json` and `configs/multi_tick_manifest.json` from the templates in `configs/`.
