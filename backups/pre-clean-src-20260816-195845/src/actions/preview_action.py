#!/usr/bin/env python3
"""Preview one explicit ECO action against a supplied current episode ODB.

Supported action JSON types are `resize_cell`, `insert_buffer` and
`remove_buffer`.  This tool
never writes the supplied state ODB and never invokes automatic repair commands.
Resize candidates use existing routed SPEF; topology-changing buffer candidates
compare placement-RC baseline and candidate because reference SPEF cannot model
new/split nets.
"""

import argparse
import hashlib
import json
import re
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any

from runtime.case_runtime import case_id, load_case, timing_setup_tcl

ROOT = Path(__file__).resolve().parents[2]
ORFS_ROOT = Path("/mnt/d/OpenROAD/OpenROAD-flow-scripts")
RUNS_DIR = ROOT / "runs"
INSTANCE_RE = re.compile(r"[A-Za-z0-9_/$\.\-\[\]]+")
MASTER_RE = re.compile(r"[A-Za-z0-9_]+")
PIN_RE = re.compile(r"[A-Za-z0-9_/$\.\-\[\]]+")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def project_relative(path: Path, label: str) -> str:
    try:
        return str(path.resolve().relative_to(ROOT.resolve()))
    except ValueError as error:
        raise ValueError(f"{label} must be inside the llm-eco-agent project directory") from error


def metric_values(report: str, metric: str) -> list[float]:
    return [float(value) for value in re.findall(rf"{metric} max\s+(-?\d+\.\d+)", report)]


def check_action(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ValueError("action JSON must contain one object")
    action_type = raw.get("type")
    if action_type == "resize_cell":
        instance, target = raw.get("instance"), raw.get("target_master")
        if not isinstance(instance, str) or not INSTANCE_RE.fullmatch(instance):
            raise ValueError("resize_cell requires a valid instance")
        if not isinstance(target, str) or not MASTER_RE.fullmatch(target):
            raise ValueError("resize_cell requires a valid target_master")
        return {"type": action_type, "instance": instance, "target_master": target}
    if action_type == "insert_buffer":
        buffer_cell, load_pins, location = raw.get("buffer_cell"), raw.get("load_pins"), raw.get("location_um")
        if not isinstance(buffer_cell, str) or not MASTER_RE.fullmatch(buffer_cell):
            raise ValueError("insert_buffer requires a valid buffer_cell")
        if not isinstance(load_pins, list) or not load_pins or not all(isinstance(pin, str) and PIN_RE.fullmatch(pin) for pin in load_pins):
            raise ValueError("insert_buffer requires one or more valid load_pins")
        if location is not None and (not isinstance(location, list) or len(location) != 2 or not all(isinstance(value, (int, float)) for value in location)):
            raise ValueError("insert_buffer location_um must be numeric [x, y] when supplied")
        action = {"type": action_type, "buffer_cell": buffer_cell, "load_pins": load_pins}
        if location is not None:
            action["location_um"] = location
        if isinstance(raw.get("source_net"), str):
            action["source_net"] = raw["source_net"]
        return action
    if action_type == "remove_buffer":
        instance = raw.get("instance")
        if not isinstance(instance, str) or not INSTANCE_RE.fullmatch(instance):
            raise ValueError("remove_buffer requires a valid current-state buffer instance")
        return {"type": action_type, "instance": instance}
    raise ValueError("action.type must be resize_cell, insert_buffer or remove_buffer")


def tcl_action(action: dict[str, Any], run_id: str) -> tuple[str, dict[str, Any]]:
    """Return explicit Tcl and generated names.  No automated repair is used."""
    if action["type"] == "resize_cell":
        return f"replace_cell {action['instance']} {action['target_master']}", {}
    if action["type"] == "remove_buffer":
        # L1 safety contract: an empty remove_buffers collection means "remove
        # all removable buffers". Resolve exactly one current-state instance
        # before calling the native primitive and fail closed otherwise.
        return f'''set eco_remove_target [get_cells -hierarchical -quiet {{{action['instance']}}}]
if {{[llength $eco_remove_target] != 1}} {{
  puts "AGENT_REMOVE_TARGET=error|resolved=[llength $eco_remove_target]"
  exit 2
}}
puts "AGENT_REMOVE_TARGET=ok|resolved=1"
rsz::remove_buffers_cmd $eco_remove_target''', {}
    suffix = re.sub(r"[^A-Za-z0-9_]", "_", run_id)
    buffer_name = f"eco_preview_buf_{suffix}"
    net_name = f"eco_preview_net_{suffix}"
    load_list = " ".join(action["load_pins"])
    location = action.get("location_um")
    location_clause = f" -location {{{location[0]} {location[1]}}}" if location is not None else ""
    command = (
        f"insert_buffer -buffer_cell {action['buffer_cell']} "
        f"-load_pins [get_pins {{{load_list}}}]{location_clause} "
        f"-buffer_name {buffer_name} -net_name {net_name}"
    )
    return command, {"buffer_name": buffer_name, "new_net_name": net_name}


def native_remove_count(report: str) -> int | None:
    """Return the final count reported by OpenROAD's native removal primitive."""
    counts = re.findall(r"\[INFO RSZ-0026\] Removed (\d+) buffers\.", report)
    return int(counts[-1]) if counts else None


def main() -> None:
    parser = argparse.ArgumentParser(description="Preview one explicit ECO action on a current episode ODB.")
    parser.add_argument("--state", required=True)
    parser.add_argument("--action", required=True, help="Path to action JSON")
    args = parser.parse_args()
    case = load_case()

    state_path = Path(args.state)
    state_path = state_path if state_path.is_absolute() else ROOT / state_path
    state_path = state_path.resolve()
    action_path = Path(args.action)
    action_path = action_path if action_path.is_absolute() else ROOT / action_path
    action_path = action_path.resolve()
    if not state_path.is_file():
        raise SystemExit(f"error: state ODB not found: {state_path}")
    if not action_path.is_file():
        raise SystemExit(f"error: action JSON not found: {action_path}")
    try:
        state_relative = project_relative(state_path, "state ODB")
        action_relative = project_relative(action_path, "action JSON")
        action = check_action(json.loads(action_path.read_text(encoding="utf-8")))
    except (ValueError, json.JSONDecodeError) as error:
        raise SystemExit(f"error: {error}") from error

    run_id = datetime.now().strftime("preview-action-%Y%m%d-%H%M%S")
    run_dir = RUNS_DIR / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    tcl_path = run_dir / "preview_action.tcl"
    raw_log_path = run_dir / "raw_openroad.log"
    result_path = run_dir / "preview.json"
    command_text, generated_names = tcl_action(action, run_id)

    if action["type"] == "resize_cell":
        action_phase = f'''puts "========== ROUTED_SPEF_BASELINE =========="
report_wns
report_tns
	remove_fillers
	puts "========== PREVIEW_ACTION =========="
	puts "AGENT_ACTION_TYPE={action['type']}"
	{command_text}
detailed_placement -max_displacement 5
if {{[catch {{check_placement}} placement_error]}} {{ puts "AGENT_PLACEMENT_CHECK=error|$placement_error" }} else {{ puts "AGENT_PLACEMENT_CHECK=ok" }}
puts "========== ROUTED_SPEF_CANDIDATE =========="
report_wns
report_tns'''
    else:
        action_phase = f'''puts "========== ROUTED_SPEF_BASELINE =========="
report_wns
report_tns
remove_fillers
puts "========== PLACEMENT_ESTIMATE_BASELINE =========="
estimate_parasitics -placement
report_wns
report_tns
	puts "========== PREVIEW_ACTION =========="
	puts "AGENT_ACTION_TYPE={action['type']}"
	{command_text}
detailed_placement -max_displacement 5
if {{[catch {{check_placement}} placement_error]}} {{ puts "AGENT_PLACEMENT_CHECK=error|$placement_error" }} else {{ puts "AGENT_PLACEMENT_CHECK=ok" }}
puts "========== PLACEMENT_ESTIMATE_CANDIDATE =========="
estimate_parasitics -placement
report_wns
report_tns'''

    tcl_path.write_text(
        f'''set ::env(LIB_FILES) [glob /OpenROAD-flow-scripts/flow/platforms/asap7/lib/NLDM/asap7sc7p5t*RVT*FF*nldm*lib*]
set ::env(REPORTS_DIR) /workspace/agent/runs/{run_id}
set ::env(SKIP_REPORT_METRICS) 1
source /OpenROAD-flow-scripts/flow/scripts/util.tcl
source /OpenROAD-flow-scripts/flow/scripts/read_liberty.tcl
read_db /workspace/agent/{state_relative}
{timing_setup_tcl(case)}
{action_phase}
exit
''',
        encoding="utf-8",
    )
    uid = subprocess.check_output(["id", "-u"], text=True).strip()
    gid = subprocess.check_output(["id", "-g"], text=True).strip()
    command = ["docker", "run", "--rm", "-u", f"{uid}:{gid}", "-v", f"{ORFS_ROOT}:/workspace/orfs", "-v", f"{ROOT}:/workspace/agent", "-w", "/workspace/agent", "openroad/orfs", "bash", "-lc", f"source /OpenROAD-flow-scripts/env.sh && openroad -exit /workspace/agent/runs/{run_id}/preview_action.tcl"]
    completed = subprocess.run(command, text=True, capture_output=True)
    report = completed.stdout + completed.stderr
    raw_log_path.write_text(report, encoding="utf-8")
    wns, tns = metric_values(report, "wns"), metric_values(report, "tns")
    placement_legal = "AGENT_PLACEMENT_CHECK=ok" in report
    remove_target_resolved = action["type"] != "remove_buffer" or "AGENT_REMOVE_TARGET=ok|resolved=1" in report
    removed_count = native_remove_count(report) if action["type"] == "remove_buffer" else None
    exact_native_removal = action["type"] != "remove_buffer" or (remove_target_resolved and removed_count == 1)

    result: dict[str, Any] = {
        "case_id": case_id(case),
        "run_id": run_id,
        "status": "error",
        "state": {"path": state_relative, "sha256": sha256(state_path)},
        "action_source": action_relative,
        "action": {**action, **generated_names},
        "read_only_contract": {"state_odb_modified": False, "reference_odb_modified": False, "automatic_repair_invoked": False},
        "physical_checks": {
            "fillers_removed_in_temporary_session": True,
            "detailed_placement_max_displacement_um": 5,
            "check_placement_legal": placement_legal,
            "remove_buffer_target_resolved_exactly_once": remove_target_resolved,
            "native_remove_buffers_count": removed_count,
            "exact_native_buffer_removal": exact_native_removal,
        },
        "raw_log": str(raw_log_path.relative_to(ROOT)),
    }

    if action["type"] == "resize_cell":
        baseline = {"wns_ps": wns[0] if len(wns) > 0 else None, "tns_ps": tns[0] if len(tns) > 0 else None}
        candidate = {"wns_ps": wns[1] if len(wns) > 1 else None, "tns_ps": tns[1] if len(tns) > 1 else None}
        result["qor_models"] = {"routed_spef_baseline": baseline, "routed_spef_candidate": candidate, "comparison_basis": "routed_spef_candidate minus routed_spef_baseline"}
        result["fidelity_note"] = "Resize preview uses routed SPEF loaded from the supplied state and incremental legalization; no automatic timing repair is invoked."
    else:
        routed = {"wns_ps": wns[0] if len(wns) > 0 else None, "tns_ps": tns[0] if len(tns) > 0 else None}
        estimated_baseline = {"wns_ps": wns[1] if len(wns) > 1 else None, "tns_ps": tns[1] if len(tns) > 1 else None}
        candidate = {"wns_ps": wns[2] if len(wns) > 2 else None, "tns_ps": tns[2] if len(tns) > 2 else None}
        result["qor_models"] = {"routed_spef_baseline": routed, "placement_estimate_baseline": estimated_baseline, "placement_estimate_candidate": candidate, "comparison_basis": "placement_estimate_candidate minus placement_estimate_baseline"}
        result["fidelity_note"] = "Buffer insertion/removal changes net topology not fully represented by reference routed SPEF. Candidate QoR is preview-only and compares only placement-RC baseline/candidate; no automatic timing repair is invoked."

    qor = result["qor_models"]
    baseline_for_delta = qor.get("routed_spef_baseline") if action["type"] == "resize_cell" else qor.get("placement_estimate_baseline")
    candidate_for_delta = qor.get("routed_spef_candidate") if action["type"] == "resize_cell" else qor.get("placement_estimate_candidate")
    if baseline_for_delta["wns_ps"] is not None and candidate_for_delta["wns_ps"] is not None:
        result["delta_wns_ps"] = candidate_for_delta["wns_ps"] - baseline_for_delta["wns_ps"]
    if baseline_for_delta["tns_ps"] is not None and candidate_for_delta["tns_ps"] is not None:
        result["delta_tns_ps"] = candidate_for_delta["tns_ps"] - baseline_for_delta["tns_ps"]
    if completed.returncode == 0 and placement_legal and exact_native_removal and result.get("delta_wns_ps") is not None:
        result["status"] = "ok"

    result_path.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))
    if completed.returncode != 0:
        raise SystemExit(completed.returncode)


if __name__ == "__main__":
    main()
