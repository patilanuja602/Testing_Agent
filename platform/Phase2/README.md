# Phase 2 — evidence-grounded C/C++ test-case engineering

**Release:** 0.3.0 engineering candidate • 2026-12-08 • Linux / Python 3.10+

**Scope:** Phase 1 v5.3.0 JSON → explicit complexity selection → per-function source verification → approved local knowledge retrieval → Qwen candidate scenarios → independent expectation checks and bounded correction → structured test cases and review/handoff. **No stubs, compiler invocation, SUT execution, runtime coverage or Phase 3 report generation.**

This is executable source code, not pseudocode. The core uses the Python standard library. A local llama.cpp server and local model weights are required for actual inference. The optional dense/extraction dependencies are not installed by this release. Formal C0–C9 conformance and client production approval are NOT claimed.

## Quick start (no Gemini, no dependency installation)

Extract the release into a **new directory**, not over the original Phase 1, Phase 2 documentation, RAG corpus or prior M0.1 files. Use the new `Phase2_Implementation` as a standalone working tree; it consumes the existing Phase 1 canonical JSON without modifying Phase 1.

```bash
cd Phase2_Implementation
sha256sum -c SHA256SUMS.txt
export PYTHONPATH="$PWD/src"
python3 -m unittest discover -s tests -v
bash scripts/synthetic_smoke.sh
```

The smoke script creates a uniquely named directory in `reports/`. It performs selection, synthetic generation, independent correction, retrieval and case metrics, CSV export and review-template creation. It runs no C/C++, loads no real model and approves no real documents. Synthetic fixture results are visibly marked and cannot be released by `review-handoff`.

## Read next

- `docs/LOCAL_INTEGRATION.md`: actual Phase 1 exports, approved knowledge, local llama.cpp, running and resuming.
- `docs/ENGINEERING_DESIGN.md`: architecture, audit mapping, trust boundaries, limitations, formal gates.
- `docs/CONTRACT_REFERENCE.md`: corpus, test-case, independent oracle and review contracts.
- `docs/VALIDATION_AND_ACCEPTANCE.md`: measured evidence, remaining work, evaluation plan for >95% target.
- `docs/M0_1_CONTRACT_AND_ACCEPTANCE.md`: preserved historical M0.1 contract, superseded in parts by this release. Its historical test log is not the current run log.
- `reports/UNIT_TEST_LOG.txt`: current test execution evidence.
- `reports/ACTUAL_PUBLIC_CORPUS_AUDIT.json`: read-only verification against the actual Phase 2 v1.2 corpus allowlist.
- `reports/SYNTHETIC_*.json/csv`: actual fixture run and metrics. Not a production performance report.

## CLI operations

Use `PYTHONPATH=src python3 -m phase2 --help`. Commands: `select`, `preflight`, `audit-allowlist`, `extract-draft`, `run`, `benchmark-retrieval`, `benchmark-cases`, `prepare-review`, `export-cases`, `review-handoff`, `hash`, `hash-model-dir`. Output files are exclusively created; database run identity is snapshot-bound. Resume a real run with the same input/config/code/model/corpus and DB, but a new output path. A crash may replay an unfinished function; terminal functions are not replayed. Fixture runs require new databases.

## Safety and operational boundaries

All processing is local. The real generator allows literal loopback HTTP only, disables proxies and redirects, checks model file hash, advertised model path/alias, chat template and context size. The operator is responsible for launching a trustworthy local server from a pinned build; the server is not cryptographically attested. No real corpus approvals are included. `APPROVED` manifests are trusted local human decisions, not signed authorization. Run in an access-controlled workspace with approved tools, restrictive file permissions, backups and network egress disabled for confidential work. Do not use cloud assistants on client source without permission. Candidate text is data, not commands. Only reviewed test cases may be handed to Phase 3; the reviewed package may still be partial. Do not use synthetic evidence in a real release.
