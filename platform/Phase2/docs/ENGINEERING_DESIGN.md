# Engineering design and scope

## Phase boundaries and source of truth

Phase 1 v5.3.0 is the frozen deterministic compiler-aware analyzer. Its actual `models/analysis_result.py`, `services/report_generator.py::build_json_dict`, `core/complexity/engine.py::_to_results`, and `core/complexity/metadata_collector.py` were inspected. It exports canonical JSON 1.0.0; `source_body` is the body cursor's exact byte span, not a substitute function implementation. The new release consumes that contract, checks the source hash and body, and retains all original fields. It does not change the complexity algorithm. The user chooses all / strictly above / at least a threshold. Unknown complexity, warnings and multi-configuration metadata are not silently merged. Phase 2 generates structured cases one function at a time; Phase 3 will handle test rendering, stubs, execution and coverage.

## Pipeline

```
canonical export → validation and selection → source-file/body verification
    → exact function context and AST intent targets
    → approved project requirements and engineering knowledge
    → lexical / optional dense retrieval and rank fusion
    → exact tokenizer preflight and bounded target batches
    → local Qwen structured candidate generation
    → schema / parameter / evidence / target checks
    → independent exact, integer or state-machine oracle
    → bounded regeneration or independent expectation correction
    → SQLite per-function checkpoints and audit events
    → candidate JSON + CSV + human review template
    → reviewed Phase 3 input, with explicit unresolved gaps
```

The orchestrator is deterministic; it is not a multi-agent system. No prompt executes as code. This is consistent with the previously designed C0–C9 contract direction: input/source facts map conceptually to C1/C7, retrieved packets to C2, structured test scenarios and checks to C3/C8, and audit to C0/C9. C4–C6 execution artifacts are Phase 3. Formal contract package v1.4 is missing, so internal contracts are labeled interim rather than claimed compliant.

## Module responsibilities

| Module | Responsibility |
|---|---|
| `common.py`, `phase1_ingestion.py` | strict JSON, hash identity, safe file paths, original metadata preservation, explicit selection |
| `source_verify.py` | source file SHA and exact body span, lossless UTF-8 |
| `extraction.py` | read-only allowlist verification, review-only extraction helpers for text/HTML/RST/PDF/DOCX |
| `knowledge.py` | approved span loading, scoped retrieval, BM25, RRF, deterministic evidence IDs |
| `dense.py`, `vector_cache.py` | optional offline embeddings, tokenizer limit, exact cosine and hash-bound persistent cache |
| `hints.py`, `context.py` | AST obligations, simple boundary hints, compact prompt, source/evidence separation |
| `contracts.py` | structural schema, typed values, source parameter arity, evidence/target validation, dispositions |
| `model.py` | local llama.cpp, model file digest, template/tokenizer checks, structured generation |
| `oracles.py` | independent exact stimuli, bounded integer and state-machine contracts, contradiction checks |
| `pipeline.py` | sequential per-function batches, mandatory requirement lane, retry, correction, conflict retention |
| `store.py` | SQLite checkpointing, single-process lock, run fingerprint, terminal accounting and event integrity |
| `output.py`, `review.py` | test-case CSV, review template, hash-bound review, Phase 3 structured handoff |
| `benchmark.py` | held-out retrieval metrics, finite gold test-case recall and correctness, abstention-aware denominator |
| `preflight.py` | Read-only per-function readiness, source/evidence/oracle gaps, model file hash and attestation checks; no inference |
| `cli.py` | explicit workflows; no model installation or SUT execution |

## Model audit traceability

The historical 20-function no-RAG audit selected Qwen2.5-Coder-7B-Instruct Q4_K_M as a conditional baseline, with 18/20 compilation and 7/20 execution success. The 35% is not test-case precision. The recovered failure-to-RAG register is a hypothesis about mitigation, not measured improvement. This release translates it into controls:

| Audit need | Control delivered | Remaining risk |
|---|---|---|
| R01 signatures | Phase 1 function ID/signature and exact indexed arguments; arity/type checks | complex ABI, overload and receiver semantics still need review |
| R02 includes | call/type metadata retained; no generated executable code | include/build environment verification is Phase 3 |
| R03 input ranges | approved project evidence, simple comparison neighbor hints, independently reviewed domains | no full C symbolic range analysis |
| R04 error enums | source metadata, requirement evidence, structured error observations, reviewed exact rules | type/declaration resolution incomplete for complex projects |
| R05 state transitions | ordered calls, isolated initial state and independent state-machine oracle | behavioral model must be authored/reviewed; no automatic state inference |
| R06 data structures | pointer/ref constraints, structured setup and exact reviewed stimulus | object lifetime, aliasing and memory validity not fully checked |
| R07 mocking | dependency facts and structured intentions | mock interface rendering/validation is Phase 3 |
| R08 arithmetic/oracles | independent bounded integer semantics, state expectations, source-vs-intent distinction, corrected proposals with lineage | floating point, mixed-width C arithmetic, CRC and domain-specific formulas require reviewed rules |
| R09 precedence | AST facts, exact boundary hints, explicit state transition precedence and competing oracle checks | AST targets are not CFG or MC/DC proof |
| R10 build | preserve configuration, independent source hash and fail closed on ambiguity | multi-configuration dispatch and full build manifest still outstanding |

A plausible citation cannot prove a behavioral expectation. The generator cannot set validation or approval flags. The validator evaluates reviewed independent rules and compares exact outputs; invalid numeric output can be replaced only when the independent rule and supplied citation establish the expectation. All original proposals and corrections are retained. The recommendation set is separate from all proposals. Humans must validate test intent and target reachability, not only numeric outcomes.

## Retrieval and document engineering

This release implements a conservative runtime knowledge gate. Original and extracted file hashes, exact section content hash, version, category, approved scope and reviewer approval are required. The existing 26-document allowlist was verified read-only and is not automatically converted into runtime approvals. Developer docs (Clang tooling, framework internals) do not establish behavior. Public testing methods inform scenario discovery, not the expected behavior of a client's function. The project requirement lane adds explicit obligations for every applicable approved passage and does not silently drop a mandatory passage to fit the prompt. Retrieval ranking is a prioritization mechanism, not evidence truth; exact approved project/configuration filtering precedes ranking. Embeddings are optional, local, exact cosine and uncalibrated until evaluated. No Qdrant/FAISS selection is implied. Section extraction requires human review of coherence, original locators and completeness. There is no automatic PDF diagram interpretation or universal semantic chunker. Large sections are blocked for coherent split/review instead of blindly sliding a fixed-size window.

## Accuracy controls and state

Two independent oracle labels matter: `SPECIFIED` and `DERIVED` can receive `EXPECTATION_VERIFIED` only via a reviewed rule. `CHARACTERIZATION`, `ASSUMPTION`, `UNKNOWN` remain investigational. Scenario basis (`EXPLICIT`, `LOGICAL_INVARIANT`, `INDUSTRY_EXPECTATION`, `ASSUMPTION`) is a separate dimension. The state-machine rule resets per case, applies guards to the pre-call state, makes atomic updates and observes pre/post state; transition overlap fails unless the approved rule explicitly uses ordered first-match precedence. Integer division truncates toward zero; signed overflow or unreviewed operations fail closed. The restricted DSL is not a general C interpreter; its fixed common range cannot represent all promotions or target ABI semantics. The model cannot create these reviewed rules.

## Security and failure model

Loopback-only HTTP, no redirects/proxy, absolute advertised model path, local model file hash, server context and chat template snapshot. This does not prove the server's loaded weights against a malicious local process; pin/authorize the binary and apply OS-level isolation. Prompt data remains untrusted. The model has no tools, subprocess, interpreter, compiler or write access. Approval manifests/review records depend on trusted local operators. Hash links detect accidental modification and partial edits, not a malicious actor able to rewrite all state. Protect the database, corpus, JSON and outputs under company policy; no automatic log export to cloud. PDF/DOCX parsers must be reviewed and sandboxed before untrusted client use. Runtime source body size and output size are bounded. Source failures, unresolved target/requirement gaps, truncated completions, missing or conflicting oracles and reviewer deferral remain visible. An interrupted unfinished function may be retried. No final case claims measured branch coverage or execution success.

## Implementation choices not yet production-frozen

Python standard-library core; SQLite rather than a new vector service; exact BM25/dense comparison before choosing ANN storage; bounded sequential processing, batch size 3, 2 attempts, 5 retrieval passages, 4096-token pilot context; local Qwen baseline; reviewed manifest and oracle DSL; no additional agent. These defaults are implementation candidates to be evaluated, not previously approved performance thresholds. The release contains no production corpus, model weights or compiled test harness. Phase 1 live integration, optional dependencies, real llama.cpp inference, model effectiveness, actual deployment security, retrieval selection, broad C/C++ semantics and Phase 3 interface sign-off remain required.
