#!/usr/bin/env python3
"""Preview exactly one explicit buffer insertion in a temporary OpenROAD session.

This is a controlled atomic-action evaluator, not an automatic repair flow.
It does not invoke repair_design, repair_timing, rebuffering, cloning, or gate
sizing.  Because insertion changes net topology, it reports the routed-SPEF
baseline separately and compares candidate QoR only against the same
placement-based RC estimate used for the candidate.
"""

import json
import re
import subprocess
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ORFS_ROOT = Path("/mnt/d/OpenROAD/OpenROAD-flow-scripts")
RUNS_DIR = ROOT / "runs"
CASE_ID = "jpeg-local-derate-01"

# Deliberate negative-control action, derived from the verified u29729 cone.
NET = "n26473"
LOAD_PIN = "u29730/C"
BUFFER_CELL = "BUFx2_ASAP7_75t_R"
LOCATION_X = 10
LOCATION_Y = 30
BUFFER_NAME = "eco_preview_buf_u29729_u29730"
NEW_NET_NAME = "eco_preview_n_u29729_u29730"


def metric_values(report: str, name: str) -> list[float]:
    return [float(value) for value in re.findall(rf"{name} max\s+(-?\d+\.\d+)", report)]


def main() -> None:
    run_id = datetime.now().strftime("preview-buffer-%Y%m%d-%H%M%S")
    run_dir = RUNS_DIR / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    tcl_path = run_dir / "preview_buffer.tcl"
    raw_log_path = run_dir / "raw_openroad.log"
    result_path = run_dir / "preview.json"

    tcl_path.write_text(
        f'''set ::env(LIB_FILES) [glob /OpenROAD-flow-scripts/flow/platforms/asap7/lib/NLDM/asap7sc7p5t*RVT*FF*nldm*lib*]
set ::env(REPORTS_DIR) /workspace/agent/runs/{run_id}
set ::env(SKIP_REPORT_METRICS) 1
source /OpenROAD-flow-scripts/flow/scripts/util.tcl
source /OpenROAD-flow-scripts/flow/scripts/read_liberty.tcl
read_db /workspace/orfs/flow/results/asap7/jpeg/base/6_final.odb
read_sdc /workspace/orfs/flow/results/asap7/jpeg/base/6_final.sdc
read_spef /workspace/orfs/flow/results/asap7/jpeg/base/6_final.spef
source /OpenROAD-flow-scripts/flow/platforms/asap7/setRC.tcl
source /workspace/agent/cases/{CASE_ID}/hidden/perturbation.tcl

puts "========== ROUTED_SPEF_BASELINE =========="
report_wns
report_tns

# Filler cells occupy all spare sites in final ODBs.  Remove only in this
# temporary process before incremental legalization; no reference file is written.
remove_fillers

# An inserted buffer creates a new/split net, for which the old routed SPEF has
# no complete RC.  Use the same placement estimate for baseline and candidate.
puts "========== PLACEMENT_ESTIMATE_BASELINE =========="
estimate_parasitics -placement
report_wns
report_tns

puts "========== PREVIEW_ACTION =========="
puts "insert_buffer -buffer_cell {BUFFER_CELL} -load_pins [get_pins {LOAD_PIN}] -location {{{LOCATION_X} {LOCATION_Y}}} -buffer_name {BUFFER_NAME} -net_name {NEW_NET_NAME}"
insert_buffer -buffer_cell {BUFFER_CELL} -load_pins [get_pins {LOAD_PIN}] -location {{{LOCATION_X} {LOCATION_Y}}} -buffer_name {BUFFER_NAME} -net_name {NEW_NET_NAME}
detailed_placement -max_displacement 5
if {{[catch {{check_placement}} placement_error]}} {{
  puts "AGENT_PLACEMENT_CHECK=error|$placement_error"
}} else {{
  puts "AGENT_PLACEMENT_CHECK=ok"
}}

puts "========== PLACEMENT_ESTIMATE_CANDIDATE =========="
estimate_parasitics -placement
report_wns
report_tns
exit
''',
        encoding="utf-8",
    )

    uid = subprocess.check_output(["id", "-u"], text=True).strip()
    gid = subprocess.check_output(["id", "-g"], text=True).strip()
    command = [
        "docker", "run", "--rm",
        "-u", f"{uid}:{gid}",
        "-v", f"{ORFS_ROOT}:/workspace/orfs",
        "-v", f"{ROOT}:/workspace/agent",
        "-w", "/workspace/agent",
        "openroad/orfs",
        "bash", "-lc",
        f"source /OpenROAD-flow-scripts/env.sh && openroad -exit /workspace/agent/runs/{run_id}/preview_buffer.tcl",
    ]
    completed = subprocess.run(command, text=True, capture_output=True)
    report = completed.stdout + completed.stderr
    raw_log_path.write_text(report, encoding="utf-8")

    wns = metric_values(report, "wns")
    tns = metric_values(report, "tns")
    placement_legal = "AGENT_PLACEMENT_CHECK=ok" in report

    # Values 0, 1, 2 correspond respectively to routed baseline, placement
    # estimate baseline, and placement estimate candidate.
    routed_baseline = {"wns_ps": wns[0] if len(wns) > 0 else None, "tns_ps": tns[0] if len(tns) > 0 else None}
    estimate_baseline = {"wns_ps": wns[1] if len(wns) > 1 else None, "tns_ps": tns[1] if len(tns) > 1 else None}
    candidate = {"wns_ps": wns[2] if len(wns) > 2 else None, "tns_ps": tns[2] if len(tns) > 2 else None}

    status = "ok" if completed.returncode == 0 and placement_legal and candidate["wns_ps"] is not None else "error"
    result = {
        "case_id": CASE_ID,
        "run_id": run_id,
        "action": {
            "type": "insert_buffer",
            "net": NET,
            "load_pins": [LOAD_PIN],
            "buffer_cell": BUFFER_CELL,
            "location_um": [LOCATION_X, LOCATION_Y],
            "buffer_name": BUFFER_NAME,
            "new_net_name": NEW_NET_NAME,
            "purpose": "negative_control_for_cell_arc_dominant_cone",
        },
        "status": status,
        "physical_checks": {
            "fillers_removed_in_temporary_session": True,
            "detailed_placement_max_displacement_um": 5,
            "check_placement_legal": placement_legal,
        },
        "qor_models": {
            "routed_spef_baseline": routed_baseline,
            "placement_estimate_baseline": estimate_baseline,
            "placement_estimate_candidate": candidate,
            "comparison_basis": "placement_estimate_candidate minus placement_estimate_baseline",
        },
        "fidelity_note": (
            "The action is one explicit branch-specific insert_buffer plus incremental legalization. "
            "No automatic timing repair is invoked. Since the action splits/creates nets not represented "
            "by the reference routed SPEF, candidate QoR is preview-only and uses placement-based RC; "
            "only the same-model delta is reported as a decision signal."
        ),
        "raw_log": str(raw_log_path.relative_to(ROOT)),
    }
    if estimate_baseline["wns_ps"] is not None and candidate["wns_ps"] is not None:
        result["delta_wns_ps"] = candidate["wns_ps"] - estimate_baseline["wns_ps"]
    if estimate_baseline["tns_ps"] is not None and candidate["tns_ps"] is not None:
        result["delta_tns_ps"] = candidate["tns_ps"] - estimate_baseline["tns_ps"]

    result_path.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))
    if completed.returncode != 0:
        raise SystemExit(completed.returncode)


if __name__ == "__main__":
    main()
