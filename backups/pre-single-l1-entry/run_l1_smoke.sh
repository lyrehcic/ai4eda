#!/usr/bin/env bash
# Canonical entrypoint for an active DeepSeek L1 episode.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
export PYTHONPATH="$ROOT/src${PYTHONPATH:+:$PYTHONPATH}"
export ECO_CASE_CONFIG="${ECO_CASE_CONFIG:-configs/jpeg-l1-buffer-seed-01-private.json}"
python3 -m agents.deepseek_agent_episode "${1:?usage: run_l1_smoke.sh <episode-id> [extra controller args]}" "${@:2}"
