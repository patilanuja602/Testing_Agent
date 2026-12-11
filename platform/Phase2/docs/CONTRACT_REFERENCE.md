# Interim contracts and independent oracle reference

All paths and values are JSON. `schemas/model_response.schema.json` and `schemas/test_case.schema.json` are machine-readable model-output shapes; the Python validator is authoritative, enforcing cross-field and source-dependent checks. Do not mistake shape validation for semantic correctness. All hashes are SHA-256, lowercase hex. `identity(x)` is SHA-256 of sorted compact UTF-8 JSON (`ensure_ascii=False`, no nonfinite numbers). `file_sha(path)` hashes exact bytes. Duplicate JSON keys and nonfinite numbers fail closed.

## Source and selection

Input is Phase 1 canonical JSON v1.0.0. Every exported row is retained. Source function IDs and explicit `configuration` identify the SUT; no name-only matching. `function_snapshot_sha256` hashes the complete exported function record. The source ID also binds exact export digest and row index. `FunctionSelection` records operator and threshold, counts, review status/reasons, report metadata and original rows. File hash and exact body byte range must verify in a real run. A source metadata snapshot with uncertain variants stays unprocessed; no silent selection of a representative. Source bytes being verified does not certify the AST or all build configurations.

## Approved corpus manifest (trusted operator artifact)

```json
{"version":"1.0","project":"Exact Phase1 project_name","documents":[]}
```

Each document must contain `document_id`, `version`, `category` (`PROJECT_REQUIREMENT`, `COMPANY_METHOD`, `PUBLIC_METHOD`), `project`, `languages`, `function_ids`, `configurations`, `original_path`, `original_sha256`, `extracted_path`, `extracted_sha256`, `license`, `status` (must be `APPROVED`), `reviewer`, `approval_id`, `sections`. `languages` is a nonempty array of C/C++. Only public methods may use project `*`. Project requirements require nonempty exact function and configuration lists. The two paths are relative to the approved root; escaping paths fail. Extracted content must be UTF-8 text or Markdown. Each section has `section` (heading ancestry), `locator` (reviewed original page/section/etc), `start_line`, `end_line` (inclusive 1-based lines in derivative), `sha256` (exact text including line endings). Overlapping spans, unapproved status, unavailable licenses, out-of-scope standards and hash mismatches fail. The synthetic example illustrates format; `FIXTURE-ONLY` approvals cannot enter real model runs. Evidence IDs include project/document/version/original and extraction hash/span/approval ID. Runtime eligibility applies before ranking; section content is not rephrased. Manual approval is not a signature or an entitlement system.

## Model response and TestCase

Each response has `cases` array and `unresolved` string array; optional `target_dispositions` are proposed NOT_APPLICABLE / UNREACHABLE / INSUFFICIENT_EVIDENCE with known target IDs, rationale and evidence IDs. None close a target automatically.

Case object:

- `title`: concise human-readable scenario.
- `scenario_basis`: EXPLICIT / LOGICAL_INVARIANT / INDUSTRY_EXPECTATION / ASSUMPTION.
- `oracle_class`: SPECIFIED / DERIVED / CHARACTERIZATION / ASSUMPTION / UNKNOWN.
- `target_ids`, `evidence_ids`: supplied IDs only, not fabricated paths or citations.
- `setup`: ordered `{"target":"...","value":TypedValue}` objects. Semantic validity of initialization is reviewed.
- `calls`: one or more ordered calls to this one selected function; every call has `arguments`: exactly one entry for every Phase 1 parameter, in index order (`{"index":0,"value":TypedValue}`). No arbitrary generated executable statements or invented SUT.
- `expected`: observable post-call results with `step` (0-based), `kind` (`return`, `out_parameter`, `state`, `dependency_call`, `error`, `no_return`), `target` (e.g. `return` or `param:0`), and `value`. Duplicate observation key forbidden. Expected results with unknown value cannot pass an independent oracle. No assertion code or executed output.
- `questions`: unresolved case questions.

TypedValue is `{"kind":"int","value":42}`. Supported kinds: `int` (integer, bool excluded), `bool`, `float` (explicit finite decimal string syntax), `null` (JSON null), `bytes` (array of 0–255), `text`, `object_ref`, `symbol`, `unknown` (JSON null). Pointer values require explicit null/object references rather than numerical addresses. Integer widths, memory lifetimes, aliasing, valid object construction and floating tolerances are not inferred. Phase 3 needs reviewed semantic representation for complex types. Unknown values remain review-required. The case ID hashes source snapshot, ordered setup/calls/expected, not title or proposed targets; separate checked proposals are retained as additional evidence. Same stimulus with different expected results is flagged as a conflict.

## Oracle manifest

```json
{"version":"1.0","project":"Exact Phase1 project_name","rules":[]}
```

Rules are separate, independently authored local records, never model-generated approvals. Every rule has `rule_id`, `kind`, `function_id`, `configuration`, `function_snapshot_sha256`, `evidence_ids` (approved project requirements with exact scope), `status: APPROVED`, `reviewer`, `approval_id`, `oracle_class` (SPECIFIED or DERIVED). See `examples/synthetic/oracles.json` for a real executable fixture example.

### Exact rules

`kind: exact` adds `stimulus: {setup: [...], calls: [...]}` and `expected: [...]`. Canonical stimulus and full ordered expected observations must match. Supports manually verified pointer/structure/state-sequence examples without interpreting arbitrary C. Do not set expected from current SUT behavior unless explicitly a separately classified characterization (not approved here).

### Integer expression rules

`kind: integer_expression`, `oracle_class: DERIVED`; adds `bounds: [min,max]`, `domain` expression, `expression`. Only one call, no setup, all integer arguments. All arithmetic uses one explicit reviewed common bound. Expressions are JSON trees, never evaluated with `eval`, `exec` or a shell. Nodes: `{"op":"const","value":3}`, `{"op":"arg","index":0}`, `{"op":"neg","value":expr}`, `{"op":"if","condition":expr,"then":expr,"else":expr}`, binary `{"op":"add","left":expr,"right":expr}`. Binary ops: add, sub, mul, div, mod, eq, ne, lt, le, gt, ge, and, or. `and`/`or` short circuit; signed division truncates toward zero; modulo follows quotient rule; overflow/division by zero fails closed. No arbitrary C, unsigned wrap, FP, casts, memory or external calls. Domain must explicitly describe authorized input region. Independent review must establish that the DSL matches the requirement and target arithmetic. A passing expression is not a proof of SUT implementation correctness.

### Stateful oracle rules

`kind: state_machine`, `oracle_class: DERIVED`; adds `bounds`, exact `setup`, `initial_state` (integer named variables), `transition_policy` (`exclusive` or explicitly approved `first_match`), ordered `transitions`. A transition is `{id,guard,updates,observations}`. `guard` and update expressions can use `{"op":"state","name":"balance"}` for pre-call state. `updates` maps state names to expressions, applied simultaneously. `observations` contains `{kind,target,expression}`, with `next_state` allowed only after the atomic update. Observations produce typed integer values at each step. State resets for every case. No matching transition or ambiguous exclusive transitions is an error, not a guessed expectation. This is an independent behavioral model, not an interpreter for the client's C/C++ function. The state oracle tests include withdraw/reject/withdraw sequences and precedence conflict controls.

## Run and review

The run snapshot binds source export, selection, config, code, model, corpus manifest, oracle manifest and source verification digests. Every terminal function has a stored result hash and a matching audit event. Model attempts contain target IDs, retrieved/supplied/omitted evidence IDs, prompt digest and raw response. The raw model response is not executable. Independent correction has `derived_from`, original contradicted candidate and `superseded_by`; both remain visible. `EXPECTATION_VERIFIED` means only exact agreement with an independently approved rule. `semantic_review` is pending or conflict-review-required until human review. `recommended_case_ids` are oracle-checked recommendations, not final approvals.

`prepare-review` outputs the exact run digest and case digests with all cases `DEFER`. The authorized reviewer replaces placeholder identity/approval ID, records APPROVE/REJECT/DEFER decisions, rationale and `verified_target_ids`. The optional `target_decisions` records `function_id`, `target_id`, `decision` (NOT_APPLICABLE or UNREACHABLE), `reason`, `evidence_ids`. Source verification, independent expectation and explicit conflict rejection are necessary for approval; semantic review remains human. Fixture runs cannot be released. Export integrity is checked, but a local attacker with write access to all files can rewrite hashes. Signatures, role-based access, production release authority and formal C0–C9 schema validation remain separate gates.

The Phase 3 handoff has approved cases, source snapshots and review records, rejected/deferred cases, unreviewed IDs, reviewed dispositions and explicit function gaps. `REVIEWED_HANDOFF` is not a compilation or execution approval. `PARTIAL_REVIEWED_HANDOFF` is not complete. Actual coverage remains `NOT_MEASURED_PHASE3`.
