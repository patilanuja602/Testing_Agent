# Accuracy evaluation candidate — 14 December 2026

## Audit findings
- Uploaded baseline passed CRC, platform and frozen Phase 1 checksums, and 231 regression tests. It is the previously combined simplified UI candidate, not evidence of a fresh real-model benchmark.
- Pipeline now accumulates valid complementary retry proposals instead of forgetting previous targets. Contradicted/superseded proposals do not satisfy the retry check. Superseded predictions are preserved for audit but not treated as active conflicts.
- Unknown argument values and observations of output objects through null arguments are rejected by the strict contract. ABI ranges, pointer lifetime, aliasing and branch reachability remain outside this coarse validation.
- Review explicitly refuses superseded proposals. Recommendation IDs omit superseded, competing or compiler-warning candidates. Verified expectations still require semantic review.
- Per-attempt inference time and elapsed time are recorded. Existing benchmark fields are preserved; generation_audit separates raw exact-gold matches, final active candidates, historical proposals and inference usage. No measured coverage claim.
- Six new offline regression tests. No frontend or Phase 1 modifications. No model weights or live Qwen inference available; no new industrial accuracy or speed measurement.
- Baseline retrieval is BM25 lexical with optional dense/hybrid. The public reference documents remain quarantined; only operator-approved project requirements and oracles may independently verify expectations.
- Raw fixture score 3/4 exact expected matches (75%); final active fixture score 3/3 (100%). These are deliberately scripted synthetic outputs, NOT Qwen accuracy; the baseline already had oracle correction. The new metrics expose the distinction.

## Live benchmark procedure
1. Preserve original installation and actual model/config; compare the old and new candidates under identical GGUF hash, context, output budget, seed, hardware, coverage criteria, selected functions and corpus revision.
2. Run platform/verify.sh and probe-model. Prepare the bundled synthetic pilot with the approved CLI workflow (`bash cli.sh prepare-pilot --authorization "Synthetic evaluation only"`). Use the resulting job and knowledge directory together and configure the same local model. Follow the CLI help for the generation command. Preserve run.json, run.sqlite and gold.
3. Score independently with `bash phase2.sh benchmark-cases /absolute/path/run.json /absolute/path/case_gold.json --output /absolute/path/new_metrics.json` from platform. Gold must match the exact function snapshot, and must be written BEFORE model generation. The generation_audit fields separate raw model predictions from corrected active candidates.
4. Broaden the held-out benchmark across multiple C/C++ functions: scalar return, boundaries, branches, compound decisions, pointer/output behavior, dependency/state behavior and unavailable source cases. Use independently reviewed requirements and expected results; do not use model-generated expectations as gold. Include configured libmodbus functions where independently reviewed evidence is available.
5. Report raw matched expectation correctness, final active matched correctness, gold recall, unmatched/malformed proposals, blocked and deferred selected functions, request count, token usage and timing. Review unmatched tests independently; do not call them correct or incorrect merely for not matching exact finite gold. Missing cases count against recall. No 95% claim from a small fixture or schema pass rate.
6. Do not silently lower coverage, drop difficult functions, fabricate RAG approvals or execute uploaded client code in Phase 2. Phase 3 execution remains separate.

Fresh regression logs in verification/; previous logs in platform/reports are historical.
