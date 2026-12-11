#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
umask 077
python=${PYTHON:-python3}
"$python" -c 'import sys; assert sys.version_info >= (3,10), "Python 3.10+ required"'
opts=(); dense=0; extract=1
while (( $# )); do
  case "$1" in
    --dense) dense=1; shift;;
    --no-extraction) extract=0; shift;;
    --offline-wheelhouse) [[ $# -ge 2 ]] || exit 2; opts+=(--no-index --find-links "$2"); shift 2;;
    *) echo "Unknown option: $1" >&2; exit 2;;
  esac
done
"$python" -m venv .venv
.venv/bin/python -m pip install "${opts[@]}" -r requirements.txt
if (( extract )); then .venv/bin/python -m pip install "${opts[@]}" -r requirements-extraction.txt; fi
if (( dense )); then .venv/bin/python -m pip install "${opts[@]}" -r requirements-dense.txt; fi
mkdir -p runs
.venv/bin/python -m pip freeze > runs/installed_requirements.lock
.venv/bin/python -m pip check
.venv/bin/python -m integration doctor --require-runtime
printf '\nDependencies installed. Use bash verify.sh --full, then bash run.sh. No model downloads performed.\n'
