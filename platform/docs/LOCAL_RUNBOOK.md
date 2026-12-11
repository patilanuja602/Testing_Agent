> **v0.4.3 update:** For progressive analysis, baseline preservation and current native acceptance blockers, see `PROGRESSIVE_WORKFLOW_0.4.3.md`. Older release-specific measurements below are historical.

# Local integration runbook

## 1. Bootstrap and verify

Run from the integrated root. Use Python 3.10+ on Ubuntu and your company's approved package sources. `setup.sh` installs the original analyzer requirements; it does not install GPU drivers or build llama.cpp. If system resource headers are missing, use an approved Clang installation and original Phase 1 build guidance. Use `UTP_LIBCLANG_FILE` or `UTP_CLANG_ISYSTEM` only with an approved, compatible installation; do not silently swap LLVM versions. Verify environment with `bash cli.sh doctor --require-runtime`.

```bash
bash setup.sh
bash verify.sh
bash verify.sh --full
```

Full verification runs only bundled trusted regression fixtures in a copy. It needs installed libclang, Streamlit and optional original compiler oracles (check skips). All generated evidence is in `runs/verification.*`. A successful core suite with a failed doctor is NOT a successful live analysis. The application is local and single-operator; no remote deployment, multi-user authorization or native parser isolation certification is provided.

## 2. Actual Clang + real Qwen pilot

Prepare the non-client, independently specified bounded addition example. The command runs the real Phase 1 parser and serializer, verifies the exported byte ranges and creates a project-scoped, synthetic oracle/gold set. If metadata is partial or configuration ambiguous, it stops and leaves evidence. No fake export is substituted.

```bash
bash cli.sh prepare-pilot --authorization 'Local non-client pilot authorized'
```

The JSON prints the job and knowledge directory. Assign those exact absolute paths:

```bash
JOB='/absolute/path/from/output'
KN="$JOB/knowledge"
GGUF='/absolute/path/to/qwen2.5-coder-7b-instruct-q4_k_m.gguf'
LLAMA_SERVER='/absolute/path/to/llama-server'
```

Use the SAME audited Qwen baseline where possible. Confirm the model's upstream repository, license, revision, trusted checksum and local runtime build according to the company policy. The integrated package does not contain its ~4.7 GB weights or inference executable. The command below records an actual local file hash; if an independently trusted hash is available, additionally provide `--expected-sha256 <digest>`.

```bash
bash cli.sh configure-model --config "$KN/config.json" \
  --output "$KN/config.local.json" --gguf "$GGUF" \
  --authorization 'RECORD: locally approved audited Qwen and runtime for synthetic pilot'
```

Start the server in terminal A:

```bash
bash cli.sh serve --config "$KN/config.local.json" --binary "$LLAMA_SERVER" --gpu-layers 0 --threads 4
```

For an authorized CUDA-enabled server and adequate memory, try an approved GPU-layer count; `--gpu-layers 0` is CPU only. The launcher pins the absolute model path, alias, context and loopback address, one inference slot. Use a locally verified llama.cpp build with `/v1/models`, `/props`, `/apply-template`, `/tokenize` and schema-constrained `/v1/chat/completions`. The official server documentation (https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md) describes these interfaces; exact build compatibility must be probed. Don't expose the server externally or attach tools/network plugins. On CPU, allow adequate timeout; this is not a 30 FPS system.

Terminal B:

```bash
bash cli.sh probe-model --config "$KN/config.local.json" --output "$JOB/model_probe.json"
bash cli.sh preflight "$JOB" --knowledge "$KN" --config "$KN/config.local.json" --mode all --output "$JOB/pilot_preflight.json"
bash cli.sh generate "$JOB" --knowledge "$KN" --config "$KN/config.local.json" --mode all
```

The output prints a generation directory. `run.json` is authoritative, `test_cases.csv`/`.xlsx` are review views, and `review_template.json` is NOT approval. Pilot project is explicitly blocked from client Phase 3 handoff. A passing model probe establishes protocol compatibility, not generation accuracy.

The historical 4096-token context is the default for comparability. If preflight/generation identifies budget limits, record a separate experiment with e.g. `--context 8192 --max-output 2000` and a matching server; verify hardware memory and don't conflate with the original audit. The pipeline splits obligations and drops lower-priority evidence only where permitted; it refuses to truncate required facts/passages. Bigger context may increase memory/time. Never suppress budget failures.

## 3. Real project use

Use `bash run.sh` for the integrated UI. Upload a ZIP with source/headers and optionally compile_commands.json. Choose language and, if necessary, exact file scope and build policy. The original phase1 UI has its full interactive configuration picker; the integrated UI accepts a policy JSON with `configuration_selection` and `command_assignments` dictionaries. If the project has ambiguous command matches or several configurations, make the selections explicitly; metadata ambiguity is not bypassed.

CLI equivalent (ZIP is a local file):

```bash
JOB=$(bash cli.sh new-job)
bash cli.sh analyze "$JOB" /absolute/project.zip --project 'ClientPilot' --language C --language C++ --report-threshold 3
bash cli.sh select "$JOB" --mode gt --threshold 3 --output "$JOB/selection_gt3.json"
bash cli.sh init-knowledge "$JOB/knowledge" --project 'ClientPilot'
```

Then follow `KNOWLEDGE_AND_ORACLES.md` for evidence. Configure local model with steps in section 2 and run preflight and generation. Threshold policy is explicit: `gt` means `>`, `ge` means `>=`, `all` does not silently discard unknown complexity (unknown/partial rows remain review-required). `--exploratory` is required to run with unresolved evidence or scope gaps. This never bypasses model-file or source-byte checks, and no exploratory outcome is automatically approved.

Source snapshots, JSON, reports, manifests, model outputs and SQLite contain confidential information. Restrict filesystem access, exclude from cloud sync, and follow company retention/deletion policies. Local generation takes place without external API calls, but the native parser and optional extraction libraries are not a security sandbox. For untrusted uploads use an approved isolated environment with outbound network blocked and restricted filesystem access. Do not allow untrusted compile flags/includes to access unrelated host files. No uploaded C/C++ is compiled or run by this platform.

## 4. Resume and experiments

Generation directories bind selection and config/corpus/oracle identities. Store binds code/model/source identity and checkpoints terminal function rows. To resume interrupted work, rerun the same command with `--resume` and same `--trial trial-001`. Completed outputs are reused, and missing derived exports are recreated. To repeat an experiment or retry a completed run's terminal failures, specify `--trial trial-002`; it starts a separate immutable experiment. Do not delete or edit `run.sqlite` to repair results. Changing model, data or config requires a new run. A completed terminal failure is not considered an interrupted row.

## 5. Evaluation commands

After authoring reviewed gold cases, use:

```bash
bash cli.sh compare-cases /absolute/run1.json /absolute/run2.json \
  --gold /absolute/case_gold.json --output /absolute/comparison.json
```

All compared runs must have same source export and selection. Raw model and oracle-checked candidate metrics are separate. Exact gold stimuli/outcomes may not cover all valid equivalent tests. Independently adjudicate unmatched candidates, keep missing/abstained functions in denominators, and report coverage later in Phase 3.

For lexical retrieval on a judged dataset:

```bash
bash cli.sh compare-retrieval --knowledge "$KN" --config "$KN/config.local.json" \
  --project 'INTEGRATION_PILOT_NOT_CLIENT' --gold "$KN/retrieval_gold.json" \
  --modes lexical --output "$JOB/lexical_metrics.json"
```

For optional dense candidates, install via `bash setup.sh --dense` (or approved offline wheels). Obtain the complete local safetensors embedding snapshot through approved channels (e.g. previously proposed BGE-M3 candidate; not finalized). Then:

```bash
bash cli.sh configure-embedding --config "$KN/config.local.json" \
  --output "$KN/config.hybrid.json" --model-dir /absolute/embedding_snapshot \
  --device cpu --cutoff 0.0 --cache "$KN/vectors.sqlite"
bash cli.sh compare-retrieval --knowledge "$KN" --config "$KN/config.hybrid.json" \
  --project 'INTEGRATION_PILOT_NOT_CLIENT' --gold "$KN/retrieval_gold.json" \
  --modes lexical dense hybrid --output "$JOB/retrieval_comparison.json"
```

Repeat with each separately hashed candidate config on the same held-out relevance set. No automatic winner is declared. Evaluate Recall@k, MRR, nDCG, no-answer rejection, load time and mean latency. The built-in pilot has only two queries and cannot select a production embedding model. Adjust cutoffs on a tuning set, freeze, then measure held-out. The current dense backend is exact cosine with SQLite caching, not an implemented external vector database or reranker. Use more advanced infrastructure only if measured scale or quality warrants it.
