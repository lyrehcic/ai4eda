#!/usr/bin/env bash
# The single public L1 demo entrypoint: agent -> trajectory -> exact WNS -> summary.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
export PYTHONPATH="$ROOT/src${PYTHONPATH:+:$PYTHONPATH}"
export ECO_CASE_CONFIG="${ECO_CASE_CONFIG:-configs/jpeg-l1-buffer-seed-01-private.json}"

python3 -m tools.run_l1_demo "${1:?usage: run_l1_smoke.sh <episode-id> [--max-rounds N]}" "${@:2}"
