#!/usr/bin/env python3
"""Read-only global QoR observation for a supplied current episode ODB.

In addition to WNS/TNS and endpoints, the result ranks large cell arcs on the
critical data paths.  This provides a discovered, non-hidden shortlist of
instances for an agent to inspect next.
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


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def project_relative(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(ROOT.resolve()))
    except ValueError as error:
        raise ValueError("state ODB must be inside the llm-eco-agent project directory") from error


def extract_between(text: str, begin: str, end: str) -> str:
    match = re.search(re.escape(begin) + r"\s*(.*?)\s*" + re.escape(end), text, re.DOTALL)
    return match.group(1) if match else ""


def to_ps(value: Any) -> float | None:
    try:
        return round(float(value) * 1e12, 3)
    except (TypeError, ValueError):
        return None


def summarize_paths(paths: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {
            "startpoint": check.get("startpoint"),
            "endpoint": check.get("endpoint"),
            "slack_ps": to_ps(check.get("slack")),
            "data_arrival_ps": to_ps(check.get("data_arrival_time")),
            "required_time_ps": to_ps(check.get("required_time")),
        }
        for check in paths.get("checks", [])
    ]


def ranked_cell_arcs(paths: dict[str, Any], limit: int = 16) -> list[dict[str, Any]]:
    """Pair adjacent same-instance timing points to estimate visible cell arcs."""
    best: dict[tuple[str, str, str], dict[str, Any]] = {}
    for path_index, check in enumerate(paths.get("checks", [])):
        source = check.get("source_path", [])
        for left, right in zip(source, source[1:]):
            instance = left.get("instance")
            if not instance or instance != right.get("instance"):
                continue
            input_arrival, output_arrival = to_ps(left.get("arrival")), to_ps(right.get("arrival"))
            if input_arrival is None or output_arrival is None:
                continue
            delay = round(output_arrival - input_arrival, 3)
            if delay <= 0:
                continue
            record = {
                "instance": instance,
                "cell": right.get("cell") or left.get("cell"),
                "input_pin": left.get("pin"),
                "output_pin": right.get("pin"),
                "input_net": left.get("net"),
                "output_net": right.get("net"),
                "cell_arc_delay_ps": delay,
                "output_slew_ps": to_ps(right.get("slew")),
                "output_load_capacitance_fF": (round(float(right["capacitance"]) * 1e15, 3) if right.get("capacitance") is not None else None),
                "evidence_path_index": path_index,
                "evidence_path_slack_ps": to_ps(check.get("slack")),
            }
            key = (str(instance), str(left.get("pin")), str(right.get("pin")))
            if key not in best or delay > best[key]["cell_arc_delay_ps"]:
                best[key] = record
    return sorted(best.values(), key=lambda item: item["cell_arc_delay_ps"], reverse=True)[:limit]


def lifecycle(report: str) -> dict[str, bool]:
    stages = ["LIBRARIES", "DB", "SDC", "SPEF", "RC", "PERTURB", "SEED_STATE", "OBSERVATION", "PATHS_BEGIN", "PATHS_END"]
    return {stage.lower(): f"AGENT_STAGE|{stage}" in report for stage in stages}


def main() -> None:
    parser = argparse.ArgumentParser(description="Observe global QoR in a current episode ODB.")
    parser.add_argument("--state", required=True)
    args = parser.parse_args()
    case = load_case()
    state_path = Path(args.state)
    state_path = state_path if state_path.is_absolute() else ROOT / state_path
    state_path = state_path.resolve()
    if not state_path.is_file():
        raise SystemExit(f"error: state ODB not found: {state_path}")
    state_relative = project_relative(state_path)

    run_id = datetime.now().strftime("observe-%Y%m%d-%H%M%S")
    run_dir = RUNS_DIR / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    tcl_path = run_dir / "observe_state.tcl"
    raw_log_path = run_dir / "raw_openroad.log"
    output_path = run_dir / "observation.json"
    tcl_path.write_text(
        f'''set ::env(LIB_FILES) [glob /OpenROAD-flow-scripts/flow/platforms/asap7/lib/NLDM/asap7sc7p5t*RVT*FF*nldm*lib*]
set ::env(REPORTS_DIR) /workspace/agent/runs/{run_id}
set ::env(SKIP_REPORT_METRICS) 1
source /OpenROAD-flow-scripts/flow/scripts/util.tcl
source /OpenROAD-flow-scripts/flow/scripts/read_liberty.tcl
puts "AGENT_STAGE|LIBRARIES"
read_db /workspace/agent/{state_relative}
puts "AGENT_STAGE|DB"
{timing_setup_tcl(case, stage_markers=True)}
puts "AGENT_OBSERVATION_BEGIN"
puts "AGENT_STAGE|OBSERVATION"
report_wns
report_tns
puts "AGENT_STAGE|PATHS_BEGIN"
puts "AGENT_PATHS_JSON_BEGIN"
report_checks -path_delay max -path_group reg2reg -endpoint_path_count 5 -format json -fields {{capacitance slew fanout net input_pin}}
puts "AGENT_PATHS_JSON_END"
puts "AGENT_STAGE|PATHS_END"
puts "AGENT_OBSERVATION_END"
exit
''',
        encoding="utf-8",
    )
    uid = subprocess.check_output(["id", "-u"], text=True).strip()
    gid = subprocess.check_output(["id", "-g"], text=True).strip()
    command = ["docker", "run", "--rm", "-u", f"{uid}:{gid}", "-v", f"{ORFS_ROOT}:/workspace/orfs", "-v", f"{ROOT}:/workspace/agent", "-w", "/workspace/agent", "openroad/orfs", "bash", "-lc", f"source /OpenROAD-flow-scripts/env.sh && openroad -exit /workspace/agent/runs/{run_id}/observe_state.tcl"]
    completed = subprocess.run(command, text=True, capture_output=True)
    report = completed.stdout + completed.stderr
    raw_log_path.write_text(report, encoding="utf-8")
    wns = re.search(r"wns max\s+(-?\d+\.\d+)", report)
    tns = re.search(r"tns max\s+(-?\d+\.\d+)", report)
    paths_json = extract_between(report, "AGENT_PATHS_JSON_BEGIN", "AGENT_PATHS_JSON_END")
    try:
        paths = json.loads(paths_json)
        parse_error = None
    except json.JSONDecodeError as error:
        paths, parse_error = {}, f"OpenROAD path JSON parse failed: {error.msg}"
    result = {
        "case_id": case_id(case),
        "run_id": run_id,
        "status": "ok" if completed.returncode == 0 and parse_error is None else "error",
        "read_only_contract": {"state_odb_modified": False, "reference_odb_modified": False, "automatic_repair_invoked": False},
        "state": {"path": state_relative, "sha256": sha256(state_path)},
        "qor": {"wns_ps": float(wns.group(1)) if wns else None, "tns_ps": float(tns.group(1)) if tns else None},
        "top_reg2reg_paths": summarize_paths(paths),
        "ranked_critical_cell_arcs": ranked_cell_arcs(paths),
        "parse_error": parse_error,
        "diagnostic": {"returncode": completed.returncode, "stages_reached": lifecycle(report)},
        "raw_log": str(raw_log_path.relative_to(ROOT)),
    }
    output_path.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))
    if completed.returncode != 0:
        raise SystemExit(completed.returncode)


if __name__ == "__main__":
    main()
