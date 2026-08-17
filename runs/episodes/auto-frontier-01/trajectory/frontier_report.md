# ECO Episode Trajectory Report

## Run summary

- **Episode:** `auto-frontier-01`
- **Status:** `ok`
- **Current state index:** `0`
- **Current state SHA-256:** `68d0be28d4172711ee69e846ccb8e0c293ab58c7d52df0cb37fe6fe0260686bf`
- **Observation budget:** 11 / 20
- **Preview budget:** 4 / 12
- **Commit budget:** 0 / 12

## Step ledger

| Step | Action type | Target | ΔWNS ps | ΔTNS ps | Decision |
|---:|---|---|---:|---:|---|
| 1 | `resize_cell` | `u29735` | -10.769999999999996 | -21.9 | rejected_by_preview |
| 2 | `resize_cell` | `u29737` | -1.6600000000000001 | -3.330000000000002 | rejected_by_preview |
| 3 | `resize_cell` | `u29734` | -14.579999999999998 | -33.33 | rejected_by_preview |
| 4 | `resize_cell` | `u29733` | -1.9499999999999993 | -3.900000000000002 | rejected_by_preview |

## Audit contract

Every detailed rationale, input action JSON, tool artifact, preview outcome, reflection, skill update and commit decision is stored in `trajectory/events.jsonl`. The report intentionally exposes structured evidence and decision rationale, not opaque private reasoning.
