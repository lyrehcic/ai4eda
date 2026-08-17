# ECO Episode Audit View

**Episode:** `auto-frontier-01`  
**Policy:** `rule_policy_baseline` unless an event states otherwise.  
**Evidence policy:** The view contains structured observations, hypotheses, tool results and decisions. It deliberately does not represent opaque private reasoning as evidence.

## State tree

| State | Parent | Origin | SHA-256 (prefix) |
|---|---:|---|---|
| `state_000` | — | immutable_reference_copy | `68d0be28d4172711` |

## Decision ledger

| Step | State | Selected action | Cell / net mechanism observed | ΔWNS ps | ΔTNS ps | Decision |
|---:|---|---|---|---:|---:|---|
| 1 | `state_000` | `resize_cell` `u29735` → `AOI21xp33_ASAP7_75t_R` | cell=15.00 ps; next-net=1.60 ps; ratio=0.107 | -10.77 | -21.90 | **rejected_by_preview** |
| 2 | `state_000` | `resize_cell` `u29737` → `MAJx3_ASAP7_75t_R` | cell=24.40 ps; next-net=0.40 ps; ratio=0.016 | -1.66 | -3.33 | **rejected_by_preview** |
| 3 | `state_000` | `resize_cell` `u29734` → `NOR2xp33_ASAP7_75t_R` | cell=11.50 ps; next-net=0.20 ps; ratio=0.017 | -14.58 | -33.33 | **rejected_by_preview** |
| 4 | `state_000` | `resize_cell` `u29733` → `MAJx3_ASAP7_75t_R` | cell=25.60 ps; next-net=0.60 ps; ratio=0.023 | -1.95 | -3.90 | **rejected_by_preview** |

## Per-step engineering rationale and evidence

### Step 1: `resize_cell` on `u29735`

**Selection rule:** lazy frontier priority: accepted-action neighbor > outcome-driven local frontier > global critical arc

**Visible/local evidence:** target `u29735` had a visible arc of — ps, local cell arc of 15.00 ps, immediate next-net delay of 1.60 ps, and output-load count of 3.

**Neighborhood frontier:** `u29734` (immediate_upstream), `u29736` (immediate_downstream), `u29736` (shared_output_net_load), `u30295` (shared_output_net_load), `u30296` (shared_output_net_load).

**Preview evidence:** legal placement = `True`; ΔWNS = -10.77 ps; ΔTNS = -21.90 ps.

**Decision:** `rejected_by_preview`.

> **Reflection:** Lazy-frontier preview of u29735 to AOI21xp33_ASAP7_75t_R on state 68d0be28d417 was legal but changed WNS by -10.77 ps and TNS by -21.90 ps. This is state-bound evidence that this equivalent resize is not a monotonic fix.

**Skill update:** `ECO-RESIZE-NONMONOTONIC-001` → confidence `0.74`, version `7`.

### Step 2: `resize_cell` on `u29737`

**Selection rule:** lazy frontier priority: accepted-action neighbor > outcome-driven local frontier > global critical arc

**Visible/local evidence:** target `u29737` had a visible arc of — ps, local cell arc of 24.40 ps, immediate next-net delay of 0.40 ps, and output-load count of 3.

**Neighborhood frontier:** `u29736` (immediate_upstream), `u29738` (immediate_downstream), `u29738` (shared_output_net_load), `u30277` (shared_output_net_load), `u30278` (shared_output_net_load).

**Preview evidence:** legal placement = `True`; ΔWNS = -1.66 ps; ΔTNS = -3.33 ps.

**Decision:** `rejected_by_preview`.

> **Reflection:** Lazy-frontier preview of u29737 to MAJx3_ASAP7_75t_R on state 68d0be28d417 was legal but changed WNS by -1.66 ps and TNS by -3.33 ps. This is state-bound evidence that this equivalent resize is not a monotonic fix.

**Skill update:** `ECO-RESIZE-NONMONOTONIC-001` → confidence `0.78`, version `8`.

### Step 3: `resize_cell` on `u29734`

**Selection rule:** lazy frontier priority: accepted-action neighbor > outcome-driven local frontier > global critical arc

**Visible/local evidence:** target `u29734` had a visible arc of — ps, local cell arc of 11.50 ps, immediate next-net delay of 0.20 ps, and output-load count of 2.

**Neighborhood frontier:** `u29733` (immediate_upstream), `u29735` (immediate_downstream), `u29735` (shared_output_net_load), `u30305` (shared_output_net_load).

**Preview evidence:** legal placement = `True`; ΔWNS = -14.58 ps; ΔTNS = -33.33 ps.

**Decision:** `rejected_by_preview`.

> **Reflection:** Lazy-frontier preview of u29734 to NOR2xp33_ASAP7_75t_R on state 68d0be28d417 was legal but changed WNS by -14.58 ps and TNS by -33.33 ps. This is state-bound evidence that this equivalent resize is not a monotonic fix.

**Skill update:** `ECO-RESIZE-NONMONOTONIC-001` → confidence `0.82`, version `9`.

### Step 4: `resize_cell` on `u29733`

**Selection rule:** lazy frontier priority: accepted-action neighbor > outcome-driven local frontier > global critical arc

**Visible/local evidence:** target `u29733` had a visible arc of — ps, local cell arc of 25.60 ps, immediate next-net delay of 0.60 ps, and output-load count of 2.

**Neighborhood frontier:** `u29732` (immediate_upstream), `u29734` (immediate_downstream), `u29734` (shared_output_net_load), `u30303` (shared_output_net_load).

**Preview evidence:** legal placement = `True`; ΔWNS = -1.95 ps; ΔTNS = -3.90 ps.

**Decision:** `rejected_by_preview`.

> **Reflection:** Lazy-frontier preview of u29733 to MAJx3_ASAP7_75t_R on state 68d0be28d417 was legal but changed WNS by -1.95 ps and TNS by -3.90 ps. This is state-bound evidence that this equivalent resize is not a monotonic fix.

**Skill update:** `ECO-RESIZE-NONMONOTONIC-001` → confidence `0.86`, version `10`.

## Current skill memory

| Skill | Status | Confidence | Version | Evidence | Counterexamples |
|---|---|---:|---:|---:|---:|
| `ECO-BUFFER-LOWNET-001` | verified | 0.78 | 1 | 1 | 0 |
| `ECO-CELL-ARC-001` | verified | 0.72 | 1 | 1 | 1 |
| `ECO-RESIZE-NONMONOTONIC-001` | verified | 0.86 | 10 | 9 | 0 |

## Artifact index

| Artifact type | Location |
|---|---|
| Machine-readable event stream | `trajectory/events.jsonl` |
| Runner counters/cache | `trajectory/runner_state.json` |
| Per-state inventories | `trajectory/inventories/` |
| Atomic action JSON files | `trajectory/actions/` |
| Raw OpenROAD logs | paths recorded by each preview/commit artifact |
