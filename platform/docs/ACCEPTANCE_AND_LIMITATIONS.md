> **v0.4.3 update:** For progressive analysis, baseline preservation and current native acceptance blockers, see `PROGRESSIVE_WORKFLOW_0.4.3.md`. Older release-specific measurements below are historical.

# Release acceptance and remaining validation

## Evidence status at packaging

This integrated candidate preserves all 155 non-Git Phase 1 source-tree files with matching SHA-256 values. Phase 1's release logs previously reported 486 passed, zero skipped; those are archived historical results, NOT freshly reproduced here. Phase 2 inherited tests: 113 passed. New integration suite: 22 passed. Tests exercise actual Phase 1 staging and JSON serialization from deliberately constructed result objects, not a fresh Clang AST. A local mock HTTP server tests the llama.cpp request/response contract, exact source verification, oracle correction, completed-run reuse and exports. Mock responses are not Qwen output. No client source or generated C/C++ was compiled/executed. No production corpus was ingested. The synthetic pilot preparation logic is tested with a labeled synthetic export, not actual Clang execution. The live prepare-pilot command is supplied for local verification.

The build environment did not have the libclang Python binding, pinned native wheel, Streamlit, sentence-transformers, llama-server, the real Qwen weights or complete embedding snapshots. A dependency install attempt failed because libclang 18.1.1 was not obtainable in this environment. A native Clang 17 shared library was present but not substituted for the validated Phase 1 pin. Browser UI, real AST pipeline, real model protocol/generation, embedding benchmark and GPU latency were NOT tested. Doctor records the blocker. No fabricated fallback replaces these components.

## Gates for a local/client release

| Gate | Evidence required | Current disposition |
|---|---|---|
| G1 Frozen Phase 1 integrity | Original hashes, regression suite in approved environment | Hashes PASS; full suite NOT RUN here |
| G2 Actual integration | Live synthetic and representative real Clang exports, body hashes, exact configuration, threshold counts | Serializer/staging tests PASS; live AST NOT RUN |
| G3 Knowledge approval | Authorized license, authenticity, extraction, scope, provenance and review; no unresolved excluded content | NOT AUTHORIZED for historical public corpus |
| G4 Local LLM runtime | Trusted GGUF provenance, actual hash, pinned compatible server, exact tokenization and protocol probe | Code/protocol mock PASS; real model NOT RUN |
| G5 Embedding/retrieval | Local hashed models, judged relevance set, held-out retrieval/latency comparisons | Lexical fixture PASS; dense NOT RUN |
| G6 Test-case quality | Reviewed held-out cases and function-level completeness; reject/correct unsupported output | Synthetic evidence only; >95% NOT MEASURED |
| G7 Security/operability | Isolated native parsing and extraction, no outbound inference traffic, retention/access control, failure/restore tests, vulnerability review | Local guardrails implemented; deployment security NOT CERTIFIED |
| G8 Formal contracts/review | C0–C9 reconciliation, signed owner approvals, independent engineering review | Interim contract; formal compliance not claimed |
| G9 Phase 3 | Stubs, harness, build, execution, coverage, mutation and defect validation | Outside current phase; NOT IMPLEMENTED |

## Measuring the target

The original audit measured 7/20 executing generated test suites (35%) and 18/20 compilable (90%). It was a no-RAG experiment on one model. Do not relabel 35% as structured-case accuracy. The ultimate >95% comparable execution success must be measured in Phase 3 on the original or equivalent controlled benchmark, including failures. It cannot be established by Phase 2 alone.

For Phase 2, freeze representative independent gold cases before inference, split tuning from held-out functions, and include C/C++, configuration-dependent functions, pointers/arrays, dependency interfaces, arithmetic/CRC, state sequences, branch precedence, and insufficient requirements. Six supplied reference projects are available under `benchmarks/reference_projects` for examination and new gold authoring; their included tests are historical reference material, not automatically an independent held-out gold set. Do not put evaluation gold in runtime RAG or ask the generator to read it.

Measure source fact readiness (all selected rows, not only eligible), retrieval recall@k/MRR/nDCG and no-answer rejection, schema validity, correct matched expectations, recall of required gold stimuli, function-level completeness, unsupported assumptions, missing/blocked functions, unresolved intent targets, unmatched candidate adjudication and latency. Separate raw proposals from oracle-checked/reviewed results. `compare-cases` uses exact reviewed stimuli/outcomes; its finite-gold gate requires strict >95% function completeness, recall and matched expectation accuracy on the independently checked subset, no unmatched recommendations and no selected functions without gold. It is conservative and not a production certification. Additional valid unmatched cases may need independent adjudication and new benchmark versions. Gold cases and acceptance thresholds must be frozen before tuning.

Run the no-RAG/source-facts exploratory baseline, approved lexical RAG, dense/hybrid candidates, and independent correction on the same immutable source export and function selection. To evaluate no-RAG use a separate empty manifest/oracle manifest and compare raw case metrics; do not claim its absent oracle subset represents model correctness. Review original and corrected candidates separately; preserve all failed attempts. Keep model hash, context, prompt, seed, configuration, corpus version and runtime build recorded; repeat experiments using distinct trial IDs. Changes to context or inference configuration are separate experimental variables.

## Known limitations and design decisions

- Python, Streamlit, SQLite, exact BM25/cosine + RRF, optional sentence-transformers, loopback llama.cpp are engineering candidate choices, not approved production stack selections. Exact cosine works for small corpora; no external Qdrant deployment, learned reranker or approximate indexing is supplied.
- Strict source readiness may block functions with warnings, macro expansion, partial semantics, special C++ callables or merged multi-configuration metadata. These are visible review cases; an integrated exhaustive symbolic path solver, native ABI oracle, general FP/CRC oracle, mock/stub generator or automatic requirement resolution is not provided. Do not weaken the gate to achieve a numeric score.
- Source byte snapshots verify the original uploaded file contents; they do not freeze every compiler header, toolchain or external dependency. Real build configurations and target ABI must be verified locally.
- The application is single trusted local operator, not an enterprise multi-user authorization platform. No sandbox, signature-based approvals, independent identity provider or at-rest encryption is implemented. The local inference server must be operated and attested by the owner; path/hash matching does not independently prove server integrity. Use isolated and access-controlled deployment; parser/extractor attack surface remains.
- Limits include 64 MiB JSON/individual file reads in Phase 2, 16k-character approved spans, bounded candidate batches/attempts, and UI subprocess time limits (15 min analysis, 4 h generation); large projects require measured scale improvements. Run interrupted generations via CLI resume. The UI is syntactically checked but not browser-smoke-tested here. XLSX cells are shortened if needed, with complete values in JSON. CSV and Excel text are sanitized.
- The freeze protects original Phase 1 files; copied Git history is excluded. Legacy experiment code/weights, models and venvs are not distributed. Original Phase 2 docs and reports remain historical; integrated changes are described here.
