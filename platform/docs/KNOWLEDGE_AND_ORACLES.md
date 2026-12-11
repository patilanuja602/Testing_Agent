# Knowledge engineering and independent oracles

## Scope and approvals

The historical public collection was audited: 26 documents, 19 conditional, 4 held and 3 excluded, zero unconditional approvals. Original bytes and audit reports are preserved in `knowledge_base/quarantine`. They are NOT a runtime index. A general implementation authorization does not grant legal/document ingestion permission. Resolve the relevant license, authenticity, extraction, scope and independent-review findings first. Do not approve developer references or evaluation data as product requirements. Use an approved isolated extraction environment for untrusted documents.

`PROJECT_REQUIREMENT` determines intended behavior for specifically identified function/configuration pairs. `COMPANY_METHOD` guides testing process. `PUBLIC_METHOD` supplies relevant methodology, not application behavior. Clang and framework manuals are often developer or Phase 3 references and need not be retrieved in Phase 2. Keep MISRA/AUTOSAR material out of this platform. Conflicting project requirements need owner resolution; never let a general reference silently override a product specification. No RAG system can guarantee absence of hallucinations.

## Draft and review workflow

After authorization, initialize a project knowledge directory with the integrated UI or CLI. Use `draft-document` for a permitted local original:

```bash
bash cli.sh draft-document "$KN" /absolute/approved-source.md \
  --document-id REQ-001 --authorization 'Extraction approval record ID'
```

For historical HOLD or CONDITIONAL files use the exact historical ID and additionally `--remediation 'Owner-approved remediation evidence ID'`. EXCLUDE is blocked. This creates an original byte copy, text derivative and a draft review record; it never edits runtime corpus.json. The historical audit remains immutable. Reconsidering an excluded item requires a separately governed new corpus decision, not this command. Verify every page/section against the original, including code/table layout, completeness, context and licenses. PDF and DOCX extraction are optional local tools. No OCR or formula/table interpretation guarantees are made. Reject extraction noise, links/stubs, truncated content and unresolved external includes. Preserve original locators. Exact spans are line-based in the reviewed derivative; the locator identifies the corresponding original page/section. Split large sections at semantic boundaries with reviewed line spans; do not cut code fences or requirements in the middle. Use the draft's proposed spans as suggestions, not approval.

A qualified authorized reviewer copies the reviewed `document` object into a NEW versioned runtime manifest, replacing placeholders with the approved category, project, exact function IDs/configurations where applicable, approved license, reviewer and approval record, and `status: APPROVED`. Add only approved section objects with `section`, `locator`, `start_line`, `end_line`, `sha256`. The section SHA is SHA-256 of the exact UTF-8 bytes for the inclusive line span including existing line endings. `phase2.sh hash` verifies file hashes. `validate-knowledge` checks source and derivative hashes, line spans, no overlaps, scope, approval fields and oracle references. Example structure is in `Phase2/examples/synthetic/corpus.json` (FIXTURE-ONLY; never reuse as production approval). The generated pilot has a separate synthetic specification and is not releasable as client output.

```bash
bash cli.sh validate-knowledge "$KN" --manifest "$KN/corpus.reviewed.json" \
  --oracles "$KN/oracles.reviewed.json" --output "$KN/validation_report.json"
```

Set `corpus_manifest` and `oracle_manifest` in a new config to the reviewed relative paths. Runtime roots are explicit; no folder crawling or default indexing. Do not edit earlier config, manifests or originals after a run. Hash binding is local integrity, not independent signature verification. Company reviewers must authenticate and approve records using the company's process. `APPROVED` fields cannot substitute for that process. This code does not resolve legal clearance or formal independent IV&V.

## Independent oracles

A test case is an input/stimulus, ordered setup and calls, expected observations and evidence. Scenario discovery basis is separate from expected-result class. A source branch can suggest a test; it cannot establish intended product behavior without approved evidence. For unknown expectations, record unresolved questions or characterization, not invented answers.

Author independent oracle rules from reviewed project requirements, not model output or a copy of SUT logic. Use the function snapshot SHA (available in preflight), exact function ID/configuration and approved `doc:` evidence IDs (available from validate-knowledge). Supported kinds:

- `exact`: independently reviewed stimulus and exact observation list, including sequences, structured values, null pointers and side effects where specified. Exactness does not prove memory/lifetime safety.
- `integer_expression`: bounded, restricted mathematical expression and domain predicates for independent arithmetic expectations. Supports signed integer operations, comparisons, short-circuit, conditionals, and explicit unsigned-width operations. Signed division truncates toward zero; divide-by-zero/overflow are not accepted as passing results.
- `state_machine`: explicit reviewed initial state, ordered transition guards, updates, observations, and explicit `exclusive` or `first_match` precedence. Each case starts from independent state; no state leakage. This is a bounded integer-state oracle, not a model of arbitrary C++ objects or external devices.

For unsigned wraparound use explicit operators with width 1–64: `uint_add`, `uint_sub`, `uint_mul`, `uint_and`, `uint_or`, `uint_xor`, `uint_shl`, `uint_shr`, `uint_div`, `uint_mod`, `uint_not`. Example expression: `{"op":"uint_add","width":8,"left":{"op":"arg","index":0},"right":{"op":"const","value":1}}`. At input 255, the reviewed 8-bit result is 0. Bounds must allow the reviewed operands and results. Shifts by width or more and out-of-domain operands are rejected. These operators represent an explicitly specified unsigned mathematical width, not implicit C integer promotions or a guessed ABI. This helps rolling counter and bitmask cases; a CRC algorithm or floating-point tolerance still requires a separately approved oracle and validation. Do not assume an arithmetic formula is correct because it is syntactically valid.

Use the synthetic examples and original Phase2 contract reference for schemas. Test each reviewed oracle against independently authored boundary/negative examples, including conflicting rules, before use. The model is not allowed to generate or approve oracle rules. Unsupported behavior remains UNVERIFIED or REVIEW_REQUIRED. Only independently verified and reviewed candidates may be considered for Phase 3 handoff; source scope and unresolved intent targets remain visible. The original C0–C9 formal validation package was unavailable, so contracts are interim and require reconciliation before client release.
