#!/usr/bin/env python3
"""Commit one approved explicit ECO action to an immutable snapshot chain.

The legacy filename remains for controller compatibility. It accepts only a
current-state-bound preview for one declared `resize_cell`, `insert_buffer`, or
`remove_buffer` action. No automatic timing repair command is ever emitted.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from runtime.case_runtime import case_id, config_path, load_case, seed_odb_host, timing_setup_tcl

ROOT = Path(__file__).resolve().parents[2]
ORFS_ROOT = Path("/mnt/d/OpenROAD/OpenROAD-flow-scripts")
RUNS_DIR = ROOT / "runs"
INSTANCE_RE = re.compile(r"[A-Za-z0-9_/$\.\-\[\]]+")
MASTER_RE = re.compile(r"[A-Za-z0-9_]+")
EPISODE_RE = re.compile(r"[A-Za-z0-9_-]+")


def json_dump(path: Path, payload: Any) -> None:
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def metrics(raw: str, metric: str) -> list[float]:
    return [float(value) for value in re.findall(rf"{metric} max\s+(-?\d+\.\d+)", raw)]


def relative(path: Path) -> str:
    return str(path.resolve().relative_to(ROOT.resolve()))


def exact_setup_slack(state: Path, label: str) -> dict[str, Any]:
    """Run the canonical unclipped exact STA measurement for one state."""
    command = [
        sys.executable,
        str(ROOT / "src" / "tools" / "measure_exact_setup_slack.py"),
        "--state",
        relative(state),
        "--label",
        label,
    ]
    env = dict(**__import__("os").environ)
    env["PYTHONPATH"] = f"{ROOT / 'src'}:{env.get('PYTHONPATH', '')}".rstrip(":")
    completed = subprocess.run(command, cwd=ROOT, env=env, text=True, capture_output=True)
    payload: dict[str, Any] | None = None
    stdout = completed.stdout.strip()
    if stdout:
        try:
            candidate = json.loads(stdout)
            if isinstance(candidate, dict) and candidate.get("operation") == "measure_exact_setup_slack":
                payload = candidate
        except json.JSONDecodeError:
            pass
    if payload is None:
        return {
            "status": "error",
            "exact_worst_setup_slack_ps": None,
            "parse_error": "canonical exact measurement returned no parseable JSON result",
            "returncode": completed.returncode,
            "stdout_tail": completed.stdout[-2000:],
            "stderr_tail": completed.stderr[-2000:],
        }
    return payload


def episode_dir(episode_id: str) -> Path:
    if not EPISODE_RE.fullmatch(episode_id):
        raise ValueError("episode_id may contain only letters, numbers, '_' and '-'")
    return RUNS_DIR / "episodes" / episode_id


def manifest_path(episode_id: str) -> Path:
    return episode_dir(episode_id) / "manifest.json"


def read_manifest(episode_id: str) -> dict[str, Any]:
    path = manifest_path(episode_id)
    if not path.is_file():
        raise FileNotFoundError(f"episode does not exist: {episode_id}")
    return json.loads(path.read_text(encoding="utf-8"))


def state_path(episode_id: str, index: int) -> Path:
    return episode_dir(episode_id) / "states" / f"state_{index:03d}.odb"


def init_episode(episode_id: str) -> dict[str, Any]:
    case = load_case()
    seed = seed_odb_host(case)
    directory = episode_dir(episode_id)
    if directory.exists():
        raise FileExistsError(f"episode already exists: {episode_id}")
    (directory / "states").mkdir(parents=True)
    (directory / "attempts").mkdir()
    initial = state_path(episode_id, 0)
    shutil.copy2(seed, initial)
    state = {"index": 0, "path": relative(initial), "sha256": sha256(initial), "origin": "immutable_fault_seed_copy"}
    manifest = {
        "case_id": case_id(case),
        "case_config": relative(config_path()),
        "episode_id": episode_id,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "reference_odb": str(seed),
        "reference_odb_sha256": sha256(seed),
        "current_state_index": 0,
        "states": [state],
        "history": [],
        "limits": {"max_committed_actions": case["actions"]["max_committed_actions"], "automatic_timing_repair_allowed": case["validation"]["automatic_timing_repair_allowed"]},
    }
    json_dump(manifest_path(episode_id), manifest)
    return {"status": "ok", "operation": "init", "episode_id": episode_id, "current_state": state, "manifest": relative(manifest_path(episode_id)), "reference_odb_modified": False}


def action_error(action: dict[str, Any], allowed: list[str]) -> str | None:
    family = action.get("type")
    if family not in allowed:
        return f"action family {family!r} is not allowed for this case"
    if family == "resize_cell":
        if not INSTANCE_RE.fullmatch(str(action.get("instance", ""))) or not MASTER_RE.fullmatch(str(action.get("target_master", ""))):
            return "resize_cell has invalid instance or target_master"
    elif family == "remove_buffer":
        if not INSTANCE_RE.fullmatch(str(action.get("instance", ""))):
            return "remove_buffer has invalid instance"
    elif family == "insert_buffer":
        load_pins = action.get("load_pins")
        if not MASTER_RE.fullmatch(str(action.get("buffer_cell", ""))) or not isinstance(load_pins, list) or not load_pins or not all(isinstance(pin, str) and INSTANCE_RE.fullmatch(pin) for pin in load_pins):
            return "insert_buffer has invalid buffer cell or load pins"
        location = action.get("location_um")
        if location is not None and (not isinstance(location, list) or len(location) != 2 or not all(isinstance(item, (int, float)) for item in location)):
            return "insert_buffer has invalid location_um"
    return None


def preview_gate(path: Path, case: dict[str, Any]) -> tuple[dict[str, Any], str | None]:
    preview = json.loads(path.read_text(encoding="utf-8"))
    if preview.get("case_id") != case_id(case):
        return preview, "preview case_id does not match active case"
    if preview.get("status") != "ok":
        return preview, "preview status is not ok"
    if preview.get("physical_checks", {}).get("check_placement_legal") is not True:
        return preview, "preview did not pass legal placement"
    error = action_error(preview.get("action", {}), case["actions"]["allowed"])
    if error:
        return preview, error
    if preview.get("action", {}).get("type") == "remove_buffer":
        physical = preview.get("physical_checks", {})
        if physical.get("exact_native_buffer_removal") is not True or physical.get("native_remove_buffers_count") != 1:
            return preview, "remove_buffer preview did not prove exactly one native buffer removal"
    wns, tns = preview.get("delta_wns_ps"), preview.get("delta_tns_ps")
    if not isinstance(wns, (int, float)) or not isinstance(tns, (int, float)):
        return preview, "preview lacks numeric same-model delta_wns_ps/delta_tns_ps"
    if wns <= 0.0 or tns < 0.0:
        return preview, "preview QoR gate requires positive WNS and non-regressing TNS"
    return preview, None


def tcl_action(action: dict[str, Any], suffix: str) -> tuple[str, dict[str, Any]]:
    if action["type"] == "resize_cell":
        return f"replace_cell {action['instance']} {action['target_master']}", dict(action)
    if action["type"] == "remove_buffer":
        # An unchecked empty native remove_buffers collection would delete every
        # removable buffer. The action must resolve exactly one current instance.
        return f'''set eco_remove_target [get_cells -hierarchical -quiet {{{action['instance']}}}]
if {{[llength $eco_remove_target] != 1}} {{
  puts "AGENT_REMOVE_TARGET=error|resolved=[llength $eco_remove_target]"
  exit 2
}}
puts "AGENT_REMOVE_TARGET=ok|resolved=1"
rsz::remove_buffers_cmd $eco_remove_target''', dict(action)
    tag = re.sub(r"[^A-Za-z0-9_]", "_", suffix)
    buffer_name, net_name = f"eco_commit_buf_{tag}", f"eco_commit_net_{tag}"
    location = action.get("location_um")
    location_clause = f" -location {{{location[0]} {location[1]}}}" if location is not None else ""
    command = f"insert_buffer -buffer_cell {action['buffer_cell']} -load_pins [get_pins {{{' '.join(action['load_pins'])}}}]{location_clause} -buffer_name {buffer_name} -net_name {net_name}"
    return command, {**action, "buffer_name": buffer_name, "new_net_name": net_name}


def commit_resize(episode_id: str, preview_path: Path) -> dict[str, Any]:
    """Commit one accepted atomic action; legacy function name is retained."""
    case = load_case()
    manifest = read_manifest(episode_id)
    preview_path = preview_path.resolve()
    if not preview_path.is_file():
        raise FileNotFoundError(f"preview JSON not found: {preview_path}")
    preview_rel = relative(preview_path)
    preview, reason = preview_gate(preview_path, case)
    if reason:
        return {"status": "rejected_by_preview_gate", "operation": "commit", "episode_id": episode_id, "preview": preview_rel, "reason": reason, "reference_odb_modified": False}

    current_index = manifest["current_state_index"]
    current = manifest["states"][current_index]
    bound = preview.get("state")
    if not isinstance(bound, dict) or bound.get("path") != current["path"] or bound.get("sha256") != current["sha256"]:
        return {"status": "rejected_by_state_gate", "operation": "commit", "episode_id": episode_id, "preview": preview_rel, "reason": "preview is not bound to the current snapshot path/SHA-256", "reference_odb_modified": False}
    if len([event for event in manifest["history"] if event["type"] == "commit"]) >= case["actions"]["max_committed_actions"]:
        return {"status": "rejected_by_budget_gate", "operation": "commit", "episode_id": episode_id, "preview": preview_rel, "reason": "max_committed_actions budget exhausted", "reference_odb_modified": False}

    action = preview["action"]
    current_state_file = ROOT / current["path"]
    exact_baseline = exact_setup_slack(current_state_file, f"{episode_id}_before_commit_{current_index}")
    next_index = current_index + 1
    attempt_id = datetime.now().strftime("commit-action-%Y%m%d-%H%M%S")
    attempt_dir = episode_dir(episode_id) / "attempts" / attempt_id
    attempt_dir.mkdir(parents=True, exist_ok=False)
    candidate = episode_dir(episode_id) / "states" / f".candidate_state_{next_index:03d}.odb"
    final = state_path(episode_id, next_index)
    command_text, executed = tcl_action(action, attempt_id)
    topology = action["type"] in {"insert_buffer", "remove_buffer"}
    if topology:
        timing = f'''remove_fillers
puts "========== PLACEMENT_ESTIMATE_BASELINE =========="
estimate_parasitics -placement
report_wns
report_tns
	puts "========== COMMIT_ACTION =========="
	puts "AGENT_ACTION_TYPE={action['type']}"
	{command_text}
	detailed_placement -max_displacement 5
if {{[catch {{check_placement}} placement_error]}} {{ puts "AGENT_PLACEMENT_CHECK=error|$placement_error"; exit 2 }} else {{ puts "AGENT_PLACEMENT_CHECK=ok" }}
puts "========== PLACEMENT_ESTIMATE_CANDIDATE =========="
estimate_parasitics -placement
report_wns
report_tns'''
        comparison = "placement_estimate_candidate minus placement_estimate_baseline"
    else:
        timing = f'''puts "========== ROUTED_SPEF_BASELINE =========="
report_wns
report_tns
	puts "========== COMMIT_ACTION =========="
	puts "AGENT_ACTION_TYPE={action['type']}"
	{command_text}
	remove_fillers
detailed_placement -max_displacement 5
if {{[catch {{check_placement}} placement_error]}} {{ puts "AGENT_PLACEMENT_CHECK=error|$placement_error"; exit 2 }} else {{ puts "AGENT_PLACEMENT_CHECK=ok" }}
puts "========== ROUTED_SPEF_CANDIDATE =========="
report_wns
report_tns'''
        comparison = "routed_spef_candidate minus routed_spef_baseline"
    candidate_rel = relative(candidate)
    tcl_path = attempt_dir / "commit_action.tcl"
    tcl_path.write_text(
        f'''set ::env(LIB_FILES) [glob /OpenROAD-flow-scripts/flow/platforms/asap7/lib/NLDM/asap7sc7p5t*RVT*FF*nldm*lib*]
set ::env(REPORTS_DIR) /workspace/agent/runs/episodes/{episode_id}/attempts/{attempt_id}
set ::env(SKIP_REPORT_METRICS) 1
source /OpenROAD-flow-scripts/flow/scripts/util.tcl
source /OpenROAD-flow-scripts/flow/scripts/read_liberty.tcl
read_db /workspace/agent/{current['path']}
{timing_setup_tcl(case)}
{timing}
write_db /workspace/agent/{candidate_rel}
exit
''',
        encoding="utf-8",
    )
    uid, gid = subprocess.check_output(["id", "-u"], text=True).strip(), subprocess.check_output(["id", "-g"], text=True).strip()
    command = ["docker", "run", "--rm", "-u", f"{uid}:{gid}", "-v", f"{ORFS_ROOT}:/workspace/orfs", "-v", f"{ROOT}:/workspace/agent", "-w", "/workspace/agent", "openroad/orfs", "bash", "-lc", f"source /OpenROAD-flow-scripts/env.sh && openroad -exit /workspace/agent/{relative(tcl_path)}"]
    completed = subprocess.run(command, text=True, capture_output=True)
    raw = completed.stdout + completed.stderr
    raw_path = attempt_dir / "raw_openroad.log"
    raw_path.write_text(raw, encoding="utf-8")
    wns, tns = metrics(raw, "wns"), metrics(raw, "tns")
    baseline = {"wns_ps": wns[0] if len(wns) > 0 else None, "tns_ps": tns[0] if len(tns) > 0 else None}
    after = {"wns_ps": wns[1] if len(wns) > 1 else None, "tns_ps": tns[1] if len(tns) > 1 else None}
    legal = "AGENT_PLACEMENT_CHECK=ok" in raw
    remove_counts = re.findall(r"\[INFO RSZ-0026\] Removed (\d+) buffers\.", raw)
    removed_count = int(remove_counts[-1]) if remove_counts else None
    remove_target_resolved = action["type"] != "remove_buffer" or "AGENT_REMOVE_TARGET=ok|resolved=1" in raw
    exact_native_removal = action["type"] != "remove_buffer" or (remove_target_resolved and removed_count == 1)
    result: dict[str, Any] = {"operation": "commit", "episode_id": episode_id, "preview": preview_rel, "action": action, "executed_action": executed, "input_state_index": current_index, "candidate_state_index": next_index, "physical_checks": {"fillers_removed_in_temporary_session": True, "check_placement_legal": legal, "remove_buffer_target_resolved_exactly_once": remove_target_resolved, "native_remove_buffers_count": removed_count, "exact_native_buffer_removal": exact_native_removal}, "qor_models": {"placement_estimate": {"baseline_wns_ps": baseline.get("wns_ps"), "baseline_tns_ps": baseline.get("tns_ps"), "candidate_wns_ps": after.get("wns_ps"), "candidate_tns_ps": after.get("tns_ps"), "delta_wns_ps": after.get("wns_ps") - baseline.get("wns_ps") if baseline.get("wns_ps") is not None and after.get("wns_ps") is not None else None, "delta_tns_ps": after.get("tns_ps") - baseline.get("tns_ps") if baseline.get("tns_ps") is not None and after.get("tns_ps") is not None else None}, "measurement_basis": "temporary placement-estimate gate; not exact worst-path STA WNS"}, "raw_log": relative(raw_path), "reference_odb_modified": False, "automatic_repair_invoked": False}
    if baseline["wns_ps"] is not None and after["wns_ps"] is not None:
        result["delta_wns_ps"] = after["wns_ps"] - baseline["wns_ps"]
    if baseline["tns_ps"] is not None and after["tns_ps"] is not None:
        result["delta_tns_ps"] = after["tns_ps"] - baseline["tns_ps"]
    exact_candidate = exact_setup_slack(candidate, f"{episode_id}_candidate_{next_index}") if candidate.is_file() else {"status": "error", "exact_worst_setup_slack_ps": None, "parse_error": "candidate ODB was not created"}
    exact_before_ps = exact_baseline.get("exact_worst_setup_slack_ps")
    exact_after_ps = exact_candidate.get("exact_worst_setup_slack_ps")
    exact_delta_ps = exact_after_ps - exact_before_ps if isinstance(exact_before_ps, (int, float)) and isinstance(exact_after_ps, (int, float)) else None
    result["qor"] = {
        "standard_wns_ps": exact_after_ps,
        "standard_wns_basis": "exact worst setup-path slack from canonical report_checks JSON",
        "standard_wns_delta_ps": exact_delta_ps,
        "baseline_standard_wns_ps": exact_before_ps,
        "gate_diagnostic": result["qor_models"]["placement_estimate"],
        "gate_diagnostic_basis": result["qor_models"]["measurement_basis"],
        "exact_baseline_measurement": exact_baseline,
        "exact_candidate_measurement": exact_candidate,
    }
    accepted = completed.returncode == 0 and legal and exact_native_removal and candidate.is_file() and exact_delta_ps is not None and exact_delta_ps > 0.0
    if not accepted:
        candidate.unlink(missing_ok=True)
        result.update({"status": "rejected_by_post_commit_validation", "reason": "candidate failed placement or same-model QoR validation"})
        return result
    candidate.replace(final)
    state = {"index": next_index, "path": relative(final), "sha256": sha256(final), "origin": f"accepted_{action['type']}_commit", "parent_state_index": current_index}
    manifest["states"].append(state)
    manifest["current_state_index"] = next_index
    manifest["history"].append({
        "type": "commit",
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "preview": preview_rel,
        "preview_state": bound,
        "action": action,
        "executed_action": executed,
        "from_state": current_index,
        "to_state": next_index,
        "qor": {
            "standard_wns_ps": exact_after_ps,
            "standard_wns_delta_ps": exact_delta_ps,
            "baseline_standard_wns_ps": exact_before_ps,
            "measurement_basis": "exact worst setup-path slack from canonical report_checks JSON",
            "gate_diagnostic": result["qor_models"]["placement_estimate"],
            "gate_diagnostic_basis": result["qor_models"]["measurement_basis"],
        },
    })
    json_dump(manifest_path(episode_id), manifest)
    result.update({"status": "ok", "current_state": state})
    return result


def undo_last_action(episode_id: str) -> dict[str, Any]:
    manifest = read_manifest(episode_id)
    current_index = manifest["current_state_index"]
    if current_index == 0:
        return {"status": "nothing_to_undo", "operation": "undo", "episode_id": episode_id, "current_state_index": 0, "reference_odb_modified": False}
    manifest["current_state_index"] = current_index - 1
    manifest["history"].append({"type": "undo", "timestamp": datetime.now().isoformat(timespec="seconds"), "from_state": current_index, "to_state": current_index - 1, "method": "snapshot_pointer_rewind"})
    json_dump(manifest_path(episode_id), manifest)
    return {"status": "ok", "operation": "undo", "episode_id": episode_id, "restored_state": manifest["states"][current_index - 1], "reference_odb_modified": False}


def show_status(episode_id: str) -> dict[str, Any]:
    manifest = read_manifest(episode_id)
    return {"status": "ok", "operation": "status", "episode_id": episode_id, "current_state": manifest["states"][manifest["current_state_index"]], "committed_action_count": len([event for event in manifest["history"] if event["type"] == "commit"]), "max_committed_actions": manifest["limits"]["max_committed_actions"], "history": manifest["history"], "reference_odb_modified": False}


def main() -> None:
    if len(sys.argv) < 3:
        raise SystemExit("Usage: python3 src/commit_resize.py {init|commit|undo|status} <episode_id> [preview.json]")
    operation, episode_id = sys.argv[1], sys.argv[2]
    try:
        if operation == "init" and len(sys.argv) == 3:
            result = init_episode(episode_id)
        elif operation == "commit" and len(sys.argv) == 4:
            result = commit_resize(episode_id, Path(sys.argv[3]))
        elif operation == "undo" and len(sys.argv) == 3:
            result = undo_last_action(episode_id)
        elif operation == "status" and len(sys.argv) == 3:
            result = show_status(episode_id)
        else:
            raise ValueError("invalid operation or argument count")
    except (ValueError, FileNotFoundError, FileExistsError, json.JSONDecodeError) as error:
        result = {"status": "error", "operation": operation, "episode_id": episode_id, "error": str(error), "reference_odb_modified": False}
    print(json.dumps(result, indent=2))
    if result["status"] == "error":
        raise SystemExit(2)


if __name__ == "__main__":
    main()
