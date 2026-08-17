#!/usr/bin/env bash
# Measure the same structured, unclipped worst reg2reg setup path for the clean
# reference, verified L1 seed and one repaired episode state. No ODB is modified.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
EPISODE_ID="${1:-l1-smoke-02}"
cd "$ROOT"

export PYTHONPATH="$ROOT/src${PYTHONPATH:+:$PYTHONPATH}"
export ECO_CASE_CONFIG=configs/jpeg-l1-buffer-seed-01-private.json

python3 -m tools.measure_exact_setup_slack \
  --label clean_reference \
  --state /mnt/d/OpenROAD/OpenROAD-flow-scripts/flow/results/asap7/jpeg/base/6_final.odb

python3 -m tools.measure_exact_setup_slack \
  --label l1_fault_seed \
  --state cases/jpeg-l1-buffer-seed-01/private/fault_seed.odb

python3 -m tools.measure_exact_setup_slack \
  --label "${EPISODE_ID}_final_state" \
  --state "runs/episodes/${EPISODE_ID}/states/state_002.odb"
