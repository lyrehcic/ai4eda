# ECO Episode Trajectory Report

## Run summary

- **Episode:** `auto-rule-01`
- **Status:** `ok`
- **Current state index:** `1`
- **Current state SHA-256:** `80eade24e1c7427e93d1d2b0ee4781c4ece25d06a2f6d4049c7a4ebd83af078e`
- **Observation budget:** 20 / 20
- **Preview budget:** 4 / 12
- **Commit budget:** 1 / 12

## Step ledger

| Step | Action type | Target | ΔWNS ps | ΔTNS ps | Decision |
|---:|---|---|---:|---:|---|
| 1 | `resize_cell` | `u29729` | -1.1699999999999982 | -2.34 | rejected_by_preview |
| 2 | `resize_cell` | `u29732` | -1.1899999999999977 | -2.3800000000000026 | rejected_by_preview |
| 3 | `resize_cell` | `u29738` | 0.08999999999999986 | 0.17999999999999972 | committed |
| 4 | `resize_cell` | `u29736` | -2.4899999999999984 | -4.990000000000002 | rejected_by_preview |

## Audit contract

Every detailed rationale, input action JSON, tool artifact, preview outcome, reflection, skill update and commit decision is stored in `trajectory/events.jsonl`. The report intentionally exposes structured evidence and decision rationale, not opaque private reasoning.
