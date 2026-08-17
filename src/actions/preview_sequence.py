#!/usr/bin/env python3
"""Preview an ordered two-resize ECO sequence against a supplied ODB state.

The sequence is never written back to the supplied state.  It is intended for
system-cluster hypotheses: each atomic replacement is followed by incremental
legalization, placement validation and routed-SPEF STA.  This preserves stepwise
attribution while allowing a final combined outcome to be measured.
"""

from __future__ import annotations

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


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def relative(path: Path, label: str) -> str:
    try:
        return str(path.resolve().relative_to(ROOT.resolve()))
    except ValueError as error:
        raise ValueError(f"{label} must be inside the llm-eco-agent project") from error


def metrics(report: str, kind: str) -> list[float]:
    return [float(value) for value in re.findall(rf"{kind} max\s+(-?\d+\.\d+)", report)]


def validate_step(raw: Any) -> dict[str, str]:
    if not isinstance(raw, dict) or raw.get("type") != "resize_cell":
        raise ValueError("each sequence action must be type resize_cell")
    instance, target = raw.get("instance"), raw.get("target_master")
    if not isinstance(instance, str) or not INSTANCE_RE.fullmatch(instance):
        raise ValueError("sequence resize action requires valid instance")
    if not isinstance(target, str) or not MASTER_RE.fullmatch(target):
        raise ValueError("sequence resize action requires valid target_master")
    return {"type": "resize_cell", "instance": instance, "target_master": target}


def validate_sequence(raw: Any) -> list[dict[str, str]]:
    actions = raw.get("actions") if isinstance(raw, dict) else None
    if not isinstance(actions, list) or len(actions) != 2:
        raise ValueError("sequence JSON requires exactly two actions")
    first, second = validate_step(actions[0]), validate_step(actions[1])
    if first["instance"] == second["instance"]:
        raise ValueError("two sequence actions must target distinct instances")
    return [first, second]


def main() -> None:
    parser = argparse.ArgumentParser(description="Preview a two-step state-bound resize sequence.")
    parser.add_argument("--state", required=True)
    parser.add_argument("--sequence", required=True, help="JSON with exactly two resize_cell actions")
    args = parser.parse_args()
    case = load_case()
    state = Path(args.state)
    state = state if state.is_absolute() else ROOT / state
    sequence_path = Path(args.sequence)
    sequence_path = sequence_path if sequence_path.is_absolute() else ROOT / sequence_path
    state, sequence_path = state.resolve(), sequence_path.resolve()
    if not state.is_file() or not sequence_path.is_file():
        raise SystemExit("error: state ODB or sequence JSON not found")
    try:
        state_rel = relative(state, "state ODB")
        sequence_rel = relative(sequence_path, "sequence JSON")
        actions = validate_sequence(json.loads(sequence_path.read_text(encoding="utf-8")))
    except (ValueError, json.JSONDecodeError) as error:
        raise SystemExit(f"error: {error}") from error
    run_id = datetime.now().strftime("preview-sequence-%Y%m%d-%H%M%S")
    run_dir = RUNS_DIR / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    tcl_path = run_dir / "preview_sequence.tcl"
    raw_path = run_dir / "raw_openroad.log"
    result_path = run_dir / "preview.json"
    a1, a2 = actions
    tcl_path.write_text(
        f'''set ::env(LIB_FILES) [glob /OpenROAD-flow-scripts/flow/platforms/asap7/lib/NLDM/asap7sc7p5t*RVT*FF*nldm*lib*]
set ::env(REPORTS_DIR) /workspace/agent/runs/{run_id}
set ::env(SKIP_REPORT_METRICS) 1
source /OpenROAD-flow-scripts/flow/scripts/util.tcl
source /OpenROAD-flow-scripts/flow/scripts/read_liberty.tcl
read_db /workspace/agent/{state_rel}
{timing_setup_tcl(case)}
puts "========== SEQUENCE_BASELINE =========="
report_wns
report_tns
remove_fillers
puts "========== SEQUENCE_STEP_1 =========="
puts "replace_cell {a1['instance']} {a1['target_master']}"
replace_cell {a1['instance']} {a1['target_master']}
detailed_placement -max_displacement 5
if {{[catch {{check_placement}} e1]}} {{ puts "AGENT_SEQUENCE_PLACEMENT_STEP1=error|$e1" }} else {{ puts "AGENT_SEQUENCE_PLACEMENT_STEP1=ok" }}
report_wns
report_tns
puts "========== SEQUENCE_STEP_2 =========="
puts "replace_cell {a2['instance']} {a2['target_master']}"
replace_cell {a2['instance']} {a2['target_master']}
detailed_placement -max_displacement 5
if {{[catch {{check_placement}} e2]}} {{ puts "AGENT_SEQUENCE_PLACEMENT_STEP2=error|$e2" }} else {{ puts "AGENT_SEQUENCE_PLACEMENT_STEP2=ok" }}
report_wns
report_tns
exit
''',
        encoding="utf-8",
    )
    uid = subprocess.check_output(["id", "-u"], text=True).strip()
    gid = subprocess.check_output(["id", "-g"], text=True).strip()
    command = ["docker", "run", "--rm", "-u", f"{uid}:{gid}", "-v", f"{ORFS_ROOT}:/workspace/orfs", "-v", f"{ROOT}:/workspace/agent", "-w", "/workspace/agent", "openroad/orfs", "bash", "-lc", f"source /OpenROAD-flow-scripts/env.sh && openroad -exit /workspace/agent/runs/{run_id}/preview_sequence.tcl"]
    completed = subprocess.run(command, text=True, capture_output=True)
    report = completed.stdout + completed.stderr
    raw_path.write_text(report, encoding="utf-8")
    wns, tns = metrics(report, "wns"), metrics(report, "tns")
    base = {"wns_ps": wns[0] if len(wns) > 0 else None, "tns_ps": tns[0] if len(tns) > 0 else None}
    step1 = {"wns_ps": wns[1] if len(wns) > 1 else None, "tns_ps": tns[1] if len(tns) > 1 else None}
    final = {"wns_ps": wns[2] if len(wns) > 2 else None, "tns_ps": tns[2] if len(tns) > 2 else None}
    legal1 = "AGENT_SEQUENCE_PLACEMENT_STEP1=ok" in report
    legal2 = "AGENT_SEQUENCE_PLACEMENT_STEP2=ok" in report
    def delta(current: dict[str, float | None], initial: dict[str, float | None], key: str) -> float | None:
        if current[key] is None or initial[key] is None:
            return None
        return current[key] - initial[key]
    result: dict[str, Any] = {
        "case_id": case_id(case),
        "run_id": run_id,
        "status": "ok" if completed.returncode == 0 and legal1 and legal2 and final["wns_ps"] is not None else "error",
        "state": {"path": state_rel, "sha256": sha256(state)},
        "sequence_source": sequence_rel,
        "actions": actions,
        "read_only_contract": {"state_odb_modified": False, "reference_odb_modified": False, "automatic_repair_invoked": False},
        "physical_checks": {"fillers_removed_in_temporary_session": True, "step1_placement_legal": legal1, "step2_placement_legal": legal2},
        "qor_models": {"routed_spef_baseline": base, "after_step_1": step1, "after_step_2_final": final, "comparison_basis": "all results use same loaded routed SPEF; sequential resize interaction is preview-only"},
        "delta_after_step_1": {"wns_ps": delta(step1, base, "wns_ps"), "tns_ps": delta(step1, base, "tns_ps")},
        "delta_final": {"wns_ps": delta(final, base, "wns_ps"), "tns_ps": delta(final, base, "tns_ps")},
        "incremental_step_2_effect": {"wns_ps": delta(final, step1, "wns_ps"), "tns_ps": delta(final, step1, "tns_ps")},
        "fidelity_note": "The two explicit resize operations are applied sequentially in one temporary OpenROAD session. Each step is legalized and checked; no automatic timing repair occurs. A positive final delta is necessary but not sufficient for a persistent commit sequence.",
        "raw_log": str(raw_path.relative_to(ROOT)),
    }
    result_path.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))
    if completed.returncode != 0:
        raise SystemExit(completed.returncode)


if __name__ == "__main__":
    main()
