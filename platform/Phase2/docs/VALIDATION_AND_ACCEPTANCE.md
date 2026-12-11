# Verification, evidence and acceptance plan

## Verified in this environment

The actual Phase 1 v5.3.0 serializer and its dataclasses were copied into a temporary directory without modifying the archive. A synthetic function record was serialized through `services.report_generator.build_json`, including the real `SourceRangeInfo`/`SourceMetadata` structure. The resulting export in `examples/synthetic/phase1_export.json` explicitly marks that Clang was not executed. Its source file and exact body byte span verify. This is actual serializer interoperability, not a complete live Phase 1 Clang integration.

The supplied Phase 2 archive's v1.2 allowlist was read, and the 26 files' actual SHA-256 hashes were independently calculated against the records. All 26 match; 19 CONDITIONAL, 4 HOLD, 3 EXCLUDE, zero APPROVED/ALLOW. `reports/ACTUAL_PUBLIC_CORPUS_AUDIT.json` records actual file hashes and source ZIP hash. No real corpus text was indexed or embedded. The prior closure of audit documentation does not remove the outstanding ingestion prohibition.

The current standard-library regression log is `reports/UNIT_TEST_LOG.txt` (113 passing tests at release preparation). Tests cover original M0.1, strict JSON, selection, file/body provenance, section integrity, approval scopes, retrieval and fusion with a mock dense backend, contract validation, integer and state-machine semantics, correction, missing evidence, context limits, audit integrity, resume, fixture release rejection, export and a mock loopback llama.cpp API. The 0.3.0 regression additions cover read-only preflight, missing/stale behavioral evidence and model prerequisites, and adaptive target splitting under simulated context pressure. They do not test a real model or real C/C++ execution.

The synthetic end-to-end fixture has one function and a deliberately incorrect 4+5=10 proposal. Its approved synthetic rule independently computes 9; the pipeline retains the original and adds a checked correction. Four candidate records, three independently checked expectations, one contradicted original. Exact gold recall is 3/3; all-candidate matched expectation accuracy is 3/4; the oracle-checked subset is 3/3. Function-level all-candidate success is 0/1 because the contradicted original is retained; checked subset success is 1/1. Two synthetic retrieval queries show one correct relevant hit and one no-answer. These tiny artificial fixtures validate mechanics, not accuracy of Qwen, RAG lift or industrial completeness.

## Remaining integration gates

| Gate | Status | Required evidence |
|---|---|---|
| Frozen Phase 1 source preserved | Archive unchanged in this task | local Git/hash verification after transfer |
| Canonical JSON and source verification | Synthetic actual serializer and unit checks passed | genuine Phase 1 Clang-generated export on reference projects, real threshold and config tests |
| Full C0–C9 baseline | Interim | recover complete approved v1.4 contract and reconcile |
| Public corpus authorization | NO-GO | remediation, license/provenance sign-off, genuine review, authorized extraction and runtime scope |
| Document extraction quality | Helpers only | format/structure/table/code/locator accuracy and actual filtering on approved sources |
| Lexical/dense retrieval | lexical and mocked dense tests | real labeled corpus, approved local embedding snapshots, compare recall/no-answer/latency; choose vector DB only if justified |
| Qwen deployment | adapter and mock API tested | actual approved llama.cpp server, GGUF hash, CPU/GPU context/memory and model inference |
| Independent oracle coverage | exact / bounded integer / state rules implemented | reviewed client requirements, independent exact rules/DSL models, broader types and semantics |
| Multi-configuration/complex callables | blocked safely | explicit per-config dispatch, receiver/template/lambda and full build semantics |
| Structured case quality | synthetic mechanics tested | real held-out reference functions, independent review, target coverage and false positives |
| Product security | software controls implemented | threat model, sandboxing of parsers, egress test, role/permission, retention, signed approvals, dependency audit |
| Phase 3 integration | structured interim handoff | approved C3/Phase 3 contract, stub/render/build/execute in separate phase |

## Benchmark plan — more than 95% is a target

Historical Qwen audit: 20 functions, 18/20 compile, 7/20 execution, no RAG. Those results describe the original generated executable tests. The Phase 2 metric is structured test-case correctness/completeness against independent behavioral evidence. Compare them only using an eventual common Phase 3 evaluation harness with the same function set and acceptance criteria. Do not relabel the original 35% as structured case accuracy.

Use fixed train/development and blind held-out projects, versioned functions/requirements, independent gold cases and oracle authors. Preserve the 20 historical functions for regression, not as the only acceptance set. Use the following ablations: model-only (replay audited baseline using the historical harness); source facts + model; source facts + approved retrieval + model; add independent validation; add bounded correction. Compare retrieval modes against gold relevant section IDs, including no-answer, stale/contradictory and distractor queries. `benchmark-retrieval` reports Recall@k, MRR, nDCG and no-answer accuracy. `benchmark-cases` exact-matches finite reviewed stimuli and outcomes; reports missed gold cases, wrong matched expectations, unmatched proposals, checked subset and all-proposal metrics. Unmatched cases require semantic human judgment, not automatic false-positive classification. Missing functions and abstentions reduce completeness; do not improve accuracy by dropping difficult inputs. The current CLI supports lexical/dense/hybrid and no-RAG experiments using explicit separate manifests; the full historical model-only harness and blinded semantic grading are not bundled.

Proposed industrial acceptance gates (owner approval required): >95% correctly validated and semantically complete function-level output on held-out scope; >95% independent expectation accuracy with denominator including unsupported/missing cases as separately tracked failure/gap; no invented approved citations, no unauthorized retrieval, no unreported dropped selected functions; explicit handling of undefined/ambiguous behavior and reproducible model+retrieval configuration. Measure coverage intent separately from actual coverage. Report confidence intervals, per-language/per-complexity/per-failure-class results, latency, retries, memory and throughput. A tiny 20-function audit cannot establish production reliability; use a statistically meaningful held-out workload. The 95% target is not achieved or guaranteed by this release.

## Local assistant usage

No Gemini code merging is needed. Run the quick-start in a separate directory and share only sanitized test counts/errors if you need help. Gemini is optional for local terminal operation after the package is reviewed; do not send confidential source, requirements, model prompts, raw output or run DB to a cloud-backed assistant without company approval. The release does not require installation of any package to run its core tests. Optional parser/embedding versions are candidate ranges, not a vetted lockfile; pin with security review locally.
