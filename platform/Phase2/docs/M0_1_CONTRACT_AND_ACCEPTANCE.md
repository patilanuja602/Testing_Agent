# M0.1 — Phase 1 handoff and function selection

Status: interim implementation candidate; isolated unit tests pass. Local integration with actual exported JSON pending. No formal C0–C9 conformance is claimed because the complete frozen contract package is not available.

## Source of truth
Phase 1 v5.3.0, `services/report_generator.py::build_json_dict` / `build_json`, `models/analysis_result.py`, `core/threshold_manager.py`, `core/complexity/engine.py::_to_results` (configuration snapshots), and `tests/test_stage5_ui_exports.py`. The serializer, not the prose schema, defines the observed export. For example, the exporter uses `file_results`, `skipped`, and `summary.analysis_warning`, not the older documentation's `files`, `skipped_files`, and `summary.warning`. The adapter preserves report metadata without renaming it.

## Interface
Input: source-derived Phase 1 canonical JSON `1.0.0`; no Excel-only reports. `all`, `gt N`, `ge N` are explicit policies. `ge` preserves Phase 1's native threshold semantics, while `gt` supports the owner's example of strictly above N. No default operator is assumed. Input size capped at 64 MiB for this pilot; no silent truncation.

Output: interim selection manifest with input SHA-256, input schema version, project name, original report metadata, selection policy, reconciled counts and one row per exported function (including excluded and unclassified rows). Original function JSON is preserved without modification; the input digest identifies the exact bytes consumed. `row_index` identifies an occurrence within that snapshot. Duplicate nonempty function IDs fail closed. A missing CCN is selected for review in `all` mode; it is `unclassified` for threshold modes.

Readiness is triage only: `ready_for_context` means minimum metadata gates passed, not oracle correctness, branch reachability or model readiness. `needs_review` retains selected but incomplete/warned functions and reasons. Configuration-specific snapshots are preserved; any nonempty configuration snapshot mapping is conservatively flagged for review, not merged or dropped. Explicit configuration-level dispatch and dependency enrichment remain later work. The declared source digest is checked for format and availability only, not verified against original source bytes. Nested metadata is preserved but not exhaustively schema-validated. The schema check is deliberately limited to the handoff subset; it is not a full JSON Schema validator.

## Planned M0 contract boundaries
These are design candidates, not frozen external schemas.

| Internal contract | Data / constraint | Architectural mapping |
|---|---|---|
| FunctionInput | immutable export identity, function identity, source provenance, exact available metadata and warnings | C1/C7 |
| FunctionSelection | explicit policy, selected/excluded/unclassified, review status, complete accounting | C1/C8 with C0/C9 |
| RetrievalContext | approved evidence IDs, document version/hash, section/span, authority, applicability and retrieval scores; missing/conflicting evidence visible | C2 |
| GenerationContext | one function/configuration, facts, evidence, test intent, model/prompt versions and context budget; no silent truncation | C1/C2 to C3 |
| TestCase | stable identity, typed inputs, setup and ordered steps, observable expected outcomes, scenario basis, independent oracle classification, evidence and open questions | C3 |
| ValidationResult | case and check IDs, pass/fail/unverified by check, evidence references, required review, revision lineage; no approval implied by valid JSON | C3/C8/C9 |

Scenario basis: EXPLICIT, LOGICAL_INVARIANT, INDUSTRY_EXPECTATION, ASSUMPTION. Oracle classification: SPECIFIED, DERIVED, CHARACTERIZATION, ASSUMPTION, UNKNOWN. Expected behavior and implementation behavior must not be conflated. Output only structured cases in Phase 2, no generated executable tests or SUT execution. No evidence corpus ingestion is authorized by M0.1.

## Install and verify
Overlay only the new files from this package into the existing `Phase2_Implementation/` directory, after checking that no target file already exists. Do not overwrite an existing file. From that directory:

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -p 'test_phase1_ingestion.py' -v
PYTHONPATH=src python3 -m phase2.phase1_ingestion /path/to/phase1_export.json --mode gt --threshold 3 --output reports/m0_selection_gt3.json
```

For all functions omit `--threshold`. For Phase 1's original semantics use `--mode ge`. Use a public or synthetic Phase 1 export first. Output files are created exclusively and never overwritten. The unit tests exercise synthetic JSON, not a live Clang-generated export. No packages are installed; Python 3.10+ standard library only.

Acceptance: test results; actual export hash and counts; exact preservation of each function and configuration snapshot; explicit boundary behavior for all, gt and ge; no lost unknown/warning rows; protected Phase 1, legacy, MISRA and RAG files unchanged. Report counts and reason codes, not raw confidential source. Check an actual public Phase 1 export before M0.1 integration sign-off. Do not mark M0 or Phase 2 complete.
