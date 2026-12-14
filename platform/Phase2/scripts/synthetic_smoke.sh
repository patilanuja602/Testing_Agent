#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
export PYTHONPATH="$PWD/src"
umask 077
out=$(mktemp -d "$PWD/reports/smoke.XXXXXXXX")
root=examples/synthetic
python3 -m phase2 select "$root/phase1_export.json" --mode all --output "$out/selection.json"
python3 -m phase2 run "$root/phase1_export.json" --root "$root" --config "$root/config.json" --mode all --fixture --db "$out/run.sqlite" --output "$out/run.json"
python3 -m phase2 benchmark-retrieval --root "$root" --config "$root/config.json" --project SYNTHETIC_PHASE2_DEMO --gold "$root/retrieval_gold.json" --output "$out/retrieval_metrics.json"
python3 -m phase2 benchmark-cases "$out/run.json" "$root/case_gold.json" --output "$out/case_metrics.json"
python3 -m phase2 export-cases "$out/run.json" --output "$out/cases.csv"
python3 -m phase2 prepare-review "$out/run.json" --output "$out/review_template.json"
python3 - "$out" <<'PY'
import json, sys
from pathlib import Path
p=Path(sys.argv[1]);run=json.loads((p/'run.json').read_text());metrics=json.loads((p/'case_metrics.json').read_text());retr=json.loads((p/'retrieval_metrics.json').read_text())
assert run['snapshot']['model']['backend']=='FIXTURE_NOT_REAL_MODEL'
assert len(run['results'])==1
assert run['results'][0]['expectation_verified_count']==3
assert metrics['wrong_matched_expectations']==1
assert metrics['oracle_checked_subset']['matched_expectation_accuracy']==1.0
assert retr['recall_at_k']==1.0 and retr['no_answer_accuracy']==1.0
print('SYNTHETIC SMOKE PASS:',p)
PY
