# ECO Benchmark Code Layout

## One Canonical Implementation per Responsibility

The project is organised around an explicit control boundary. `runtime` owns
case selection and artifacts; `actions` owns the only mutable ECO operations;
`agents` owns tool masks and policy loops; `tools` owns read-only measurement;
and `oracles` remain private calibration programs. A model never receives raw
oracle artifacts or arbitrary Tcl access.

| Directory | Canonical contents | Responsibility |
|---|---|---|
| `src/runtime/` | `case_runtime.py`, `eco_runtime.py` | Case-scoped ODB/STA setup, JSON artifacts, sanctioned subprocess calls |
| `src/actions/` | `preview_action.py`, `commit_action.py` | Preview and commit explicit resize / insert-buffer / remove-buffer operations |
| `src/agents/` | `deepseek_agent_episode.py`, `formal_deepseek_episode.py` | Controller masks, budgets, DeepSeek trajectory and audit logic |
| `src/tools/` | `measure_exact_setup_slack.py` | Read-only exact QoR measurement from structured STA data |
| `src/oracles/` | Existing `oracle_*.py` programs until phase-two archival | Private case construction and diagnostics; never agent-visible |
| `src/legacy/` | Existing historical `episode_*.py` programs until phase-two archival | Retained only for past demo/reproduction compatibility |

## Compatibility Rule

The historical root commands `src/preview_action.py`, `src/commit_resize.py`,
`src/deepseek_agent_episode.py`, `src/formal_deepseek_episode.py`,
`src/case_runtime.py`, and `src/eco_runtime.py` remain as thin wrappers. Old
scripts and documented commands therefore continue to run, while all new work
imports the canonical implementation from the structured directories.

## Active L1 Flow

```text
configs/jpeg-l1-buffer-seed-01-private.json
        ↓
runtime/case_runtime.py
        ↓
agents/deepseek_agent_episode.py
        ↓
actions/preview_action.py → actions/commit_action.py
        ↓
runs/episodes/<episode-id>/ manifest + state ODB chain + trajectory
```

`tools/measure_exact_setup_slack.py` is intentionally outside this mutation
flow: it reports the first structured `report_checks -path_delay max` path
without using clipped violation-summary WNS.

For the three required L1 comparison states, run the one-command wrapper:

```bash
bash scripts/measure_l1_exact_wns.sh l1-smoke-02
```
