# Phase 2 engineering candidate 0.3.0

This release consolidates the M0.1 ingestion component, the integrated 0.2.0 engineering implementation and further hardening. It is a standalone candidate for review and controlled local integration, not an approved production release or a replacement for Phase 1.

## Additional controls

- Read-only `preflight`: exact source byte verification, selection accounting, applicable approved evidence, snapshot-bound independent oracle readiness, local model hash and operator-attestation checks. No model or embedding inference.
- Adaptive splitting of oversize multi-target prompt batches. Every mandatory passage and complete source snapshot remains intact; single-target overflows remain explicit blockers. No context size inflation or silent source truncation.
- Local model adapter rejects malformed HTTP response shapes; the final handoff remains partial when any source was skipped or a case explicitly deferred.
- Nine additional automated checks (113 total), including a simulated token-pressure case. A fresh synthetic integration run is included.

## Constraints

The real corpus remains unapproved, actual Qwen and dense-model inference have not been run in this environment, the full approved C0–C9 schema package was not supplied, and no client code was executed. Existing source facts are retained; full semantic path solving, complex C++ receivers, multi-configuration dispatch and broader independent oracle semantics are still engineering tasks. All release gates in `VALIDATION_AND_ACCEPTANCE.md` remain applicable. The target of >95% accuracy is not a measured result.
