#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
EPISODE_ID="${1:-l1-smoke-02}"
cd "$ROOT"
export PYTHONPATH="$ROOT/src${PYTHONPATH:+:$PYTHONPATH}"

export ECO_CASE_CONFIG=configs/jpeg-l1-buffer-seed-01-private.json
python3 -m tools.learn_from_episode --episode "$EPISODE_ID"
python3 -m tools.audit_memory_use --episode "$EPISODE_ID"
