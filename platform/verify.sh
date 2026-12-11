#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
umask 077
export PYTHONDONTWRITEBYTECODE=1 HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1
PY=${PYTHON:-.venv/bin/python}
PY_FOUND=$(command -v "$PY")
PY="$(cd "$(dirname "$PY_FOUND")" && pwd)/$(basename "$PY_FOUND")"
mkdir -p runs
out=$(mktemp -d "$PWD/runs/verification.XXXXXXXX")
sha256sum -c PHASE1_FROZEN_SHA256.txt > "$out/phase1_integrity.log"
"$PY" - <<'PYBASE' > "$out/baseline_integrity.log"
import hashlib, zipfile
from pathlib import Path
with zipfile.ZipFile('baseline/Phase1_v5.3.0.zip') as z:
    assert z.testzip() is None
    for line in Path('baseline/PHASE1_V5.3.0_SHA256.txt').read_text().splitlines():
        expected, name = line.split('  ', 1)
        assert hashlib.sha256(z.read(name)).hexdigest() == expected, name
        print(name + ': OK (original baseline)')
PYBASE
PYTHONPATH="$PWD/Phase2/src" "$PY" -m unittest discover -s Phase2/tests -v 2>&1 | tee "$out/phase2_tests.log"
"$PY" -m unittest discover -s tests -v 2>&1 | tee "$out/integration_tests.log"
"$PY" -m integration doctor | tee "$out/doctor.json"
if [[ ${1:-} == --full ]]; then
  "$PY" -m integration doctor --require-runtime > "$out/runtime_ready.json"
  # Full Phase 1 suite may compile/run TRUSTED shipped test fixtures; never run on customer uploads.
  # Disposable copy keeps the frozen source tree unchanged.
  cp -a Phase1 "$out/phase1_test_copy"
  (cd "$out/phase1_test_copy" && "$PY" -m pytest -q -p no:cacheprovider) 2>&1 | tee "$out/phase1_tests.log"
  "$PY" -m integration prepare-pilot --runs "$out/pilots" --authorization 'Operator invoked full verification on bundled synthetic fixtures only' | tee "$out/live_analysis_pilot.json"
fi
printf '\nVerification evidence: %s\n' "$out"
