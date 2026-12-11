# v0.4.2 — Phase 1 responsive workflow and bounded Phase 2 selection

## Design
The frozen Phase1 source tree is unchanged. UI analysis still calls its real
stager, analyzer and JSON serializer in an isolated subprocess. The worker
creates the same exact private source snapshot and hash manifest. It does not
invoke the model server, embedding model, RAG extraction or retrieval. The new
`--fast-display` switch skips optional Phase 1 Excel/CSV construction; the CLI
without this switch retains the original behavior. The JSON export is mandatory
for the Phase 2 handoff. The UI checks the snapshot once after analysis, retains
the display data in the session, and previews selection without repeatedly
hashing the project. Before generation the worker independently validates the
report, all source file hashes, and each eligible function's exact body span.
No integrity gate has been removed from the generation path. The displayed
session snapshot is not an authorization to generate from a modified job.

## Workflow
1. Start with no prior results. Choose Files or ZIP, or Folder. Click Analyze.
2. Inspect the table, click a row to see its source and all structured facts.
3. Choose All or inclusive From/To complexity. Bounds are the actual observed
   positive CCNs. Equal bounds work; a reverse range is rejected. Unknown CCN
   is not zero and cannot enter a numerical range. All retains review rows.
4. Select statement, branch, MC/DC or any nonempty combination.
5. Generate with the configured local model and authorized knowledge. The
   backend enforces the range again. It processes selected known functions in
   descending CCN with original row index as a stable tie-breaker. Each function
   receives its own context and evidence, in bounded target batches where needed.
   The audit preserves original row indices and records all selection outcomes.
6. Copy candidates or download TXT/CSV/XLSX/JSON. Actual execution coverage is
   unmeasured. Incomplete or conflicting evidence requires review.

Folder selection requires Streamlit >=1.51. Relative paths supplied by the
browser are preserved in a temporary stored ZIP, then the frozen Phase 1 ZIP
safety checks apply. Non-compile-database JSON files are ignored in folder mode.
If the browser flattens folder names or omits required files, upload a genuine
project ZIP instead. Optional build settings are available only after upload.
Configure per-project RAG and model paths once; environment variables
AI_TESTING_KNOWLEDGE_ROOT and AI_TESTING_MODEL_CONFIG set their UI defaults.
No corpus approvals or model changes are made in this release.

## Measure performance on the same source
Stop the existing application. From the integrated project root:

```bash
source .venv/bin/activate
python -c 'import streamlit; print(streamlit.__version__)'
# Only if below 1.51: install from your approved package source.
python -m pip install 'streamlit>=1.51,<2.0'
# Run one command at a time with the same ZIP, language and build flags.
INPUT="$HOME/industrial_cpp_benchmark/source_inputs/libmodbus.zip"
JOB_FAST=$(bash cli.sh new-job)
/usr/bin/time -f 'wall=%e s' bash cli.sh analyze "$JOB_FAST" "$INPUT" --project libmodbus --language C --fast-display
JOB_FULL=$(bash cli.sh new-job)
/usr/bin/time -f 'wall=%e s' bash cli.sh analyze "$JOB_FULL" "$INPUT" --project libmodbus --language C
```

Both commands emit `timings_s` and write `analysis_manifest.json`. Compare
`stage_uploads`, `source_snapshot`, `phase1_analysis`, `json_export`, and
`optional_reports`. UI wall time also includes upload-file preparation,
subprocess startup, manifest checking, and parsing the display export (not
browser rendering/network upload). Run alternating trials on identical inputs;
compare cold and warm separately. A large real project may legitimately take
seconds due to translation units, headers, macro variants and dependencies.
Do not compare one small file to a full project or remove metadata to meet a
latency target. Old CLI `all`, `gt`, `ge` still work. Example bounded selection:

```bash
# Use actual bounds from the report, not arbitrary out-of-range values.
bash cli.sh select "$JOB_FAST" --mode range --threshold 3 --upper-threshold 10
```

## Verification scope
113 inherited Phase 2 tests and 43 integration/UI tests pass in the build
environment. Tests cover selection boundary validation, audit order, folder
path safety, fast path avoiding optional exports, and the original staging and
serializer with simulated analysis results. No live libclang/Streamlit runtime
is available in this environment; actual browser behavior, same-input latency,
real Qwen quality and retrieval performance must be verified locally. Existing
64 MiB canonical-report limit and other pilot limits remain in force. No claim
of improved CCN accuracy, 95% model accuracy, or achieved coverage is made.
