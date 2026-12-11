# AI Software Testing Platform — integrated engineering candidate 0.4.6

Phase 1 v5.3.0-derived performance candidate (original frozen archive preserved) + Phase 2 core v0.3.2 + local integration layer.
**This is runnable source code, not a design-only delivery. It is not production-certified.**

## New in 0.4.6 — Phase 2 performance candidate

Read [V0.4.6_VALIDATION.md](docs/V0.4.6_VALIDATION.md) before starting inference. Compact reversible prompt facts and timeout containment are implemented; actual tokenizer and model performance acceptance remain pending. Existing Phase 1 and retained-worker implementation are unchanged. Use a new run; do not resume an old checkpoint with changed code.

## Start here (Ubuntu, Python 3.10+)

Extract the ZIP into a NEW directory; do not replace the original workspace. Open its root in VS Code.

```bash
sha256sum -c SHA256SUMS.txt
bash setup.sh
bash verify.sh
bash run.sh
```

`setup.sh` creates `.venv` and installs the original Phase 1 dependencies plus optional document extraction. It does not acquire model weights. If package downloads are forbidden, use `bash setup.sh --offline-wheelhouse /absolute/approved/wheels`. For dense embeddings add `--dense`. Do not change the pinned libclang version merely to work around installation failures. `bash verify.sh --full` additionally runs the original Phase 1 test suite on a disposable COPY and a live synthetic Clang-to-Phase2 handoff; the suite may compile/run its shipped trusted fixtures, so use only an authorized development environment. No uploaded C/C++ is compiled or executed by the platform.

The application binds to `127.0.0.1`. The default UI now starts with an empty upload page and shows only the current session’s explicitly analyzed project. Choose ALL or an inclusive observed CCN From/To range, then any nonempty combination of statement, branch and MC/DC test-design criteria. The pipeline retains approval-gated retrieval, validation, checkpointing and reviewed handoff. Test cases can be copied or downloaded as TXT/JSON/CSV/XLSX. See [PROGRESSIVE_WORKFLOW_0.4.3.md](docs/PROGRESSIVE_WORKFLOW_0.4.3.md). The legacy strict greater-than and lower-bound operators remain available via the CLI. The UI progressive path defers semantic enrichment and omits optional complexity spreadsheets; the CLI still provides them unless --fast-display is given. The standalone Phase 1 UI remains available via `bash run.sh --phase1` using the candidate engine in full mode.

## Performance acceptance (required)

See [V0.4.5_VALIDATION.md](docs/V0.4.5_VALIDATION.md) for the opt-in interactive retained worker, native acceptance benchmark and remaining limitations. The default application uses verified replay. Preserve the verified v0.4.3 deployment and v0.4.4 candidate until the new worker passes native and UI acceptance.

## First real model experiment

Follow [LOCAL_RUNBOOK.md](docs/LOCAL_RUNBOOK.md) before using client material. The `prepare-pilot` command runs the original analyzer on a bundled synthetic function and creates a separate, synthetic specification and independent oracle bound to the actual exported function snapshot. It does not approve real client data. Configure your existing GGUF and local `llama-server`, probe the server, and run the pilot from the CLI or integrated UI. No manual Gemini code generation or merging required.

## Important boundaries

- The original 155 Phase 1 files are retained byte-for-byte in `baseline/Phase1_v5.3.0.zip`. The active candidate contains controlled performance modifications; the original baseline manifest is preserved separately. Native equivalence remains an acceptance gate.
- Phase 2 produces structured candidate test cases; even an oracle-checked expectation does not prove coverage, reachability or complete semantics. Human review is separate.
- Phase 3 (stubs, compilation, execution, coverage, defect reports) is NOT implemented or run here.
- All 26 historical public corpus files remain in `knowledge_base/quarantine` with original audit reports. Zero unconditional approvals. Do not index quarantine. Drafting, reviewing, and using approved spans are distinct actions.
- The local operator controls models, manifests, requirements and execution. Hashes detect changes against a trusted local reference, not a malicious administrator who rewrites every record.
- The 35% prior audit was execution success; the >95% target is not yet measured. Phase 2 structured quality metrics and Phase 3 execution metrics are different.

## Evidence and docs

- `reports/PHASE1_INTEGRITY.txt`, `reports/PHASE2_TESTS.txt`, `reports/INTEGRATION_TESTS.txt`, `reports/DOCTOR.json`: actual build-environment checks.
- [LOCAL_RUNBOOK.md](docs/LOCAL_RUNBOOK.md): install, real pilot, integration, production workflow.
- [KNOWLEDGE_AND_ORACLES.md](docs/KNOWLEDGE_AND_ORACLES.md): approval-gated RAG and independent oracle authoring.
- [ACCEPTANCE_AND_LIMITATIONS.md](docs/ACCEPTANCE_AND_LIMITATIONS.md): evidence, metrics, blockers, acceptance and deployment constraints.
- `Phase2/docs/`: original core engineering documentation, applicable except explicitly superseded in integrated release.
- `docs/Phase1_release_evidence/`: historical release evidence, not fresh test results.
