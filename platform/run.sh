#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
umask 077
export PYTHONDONTWRITEBYTECODE=1 HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1
export STREAMLIT_BROWSER_GATHER_USAGE_STATS=false
PY=.venv/bin/python
[[ -x "$PY" ]] || { echo 'Run bash setup.sh first.' >&2; exit 2; }
if [[ ${1:-} == --phase1 ]]; then
  cd Phase1
  exec ../.venv/bin/python -m streamlit run app.py --server.address 127.0.0.1 --browser.gatherUsageStats false
fi
exec "$PY" -m streamlit run app.py --server.address 127.0.0.1 --browser.gatherUsageStats false
