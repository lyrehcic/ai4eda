#!/usr/bin/env python3
"""Read-only local timing-cone observation for the JPEG/ASAP7 ECO case.

A fresh OpenROAD container loads the immutable post-route reference and applies
the case's hidden derate internally.  The agent receives a compact local
summary; complete OpenROAD text remains only in the per-run raw log.
"""

import json
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
CASE_ID = "jpeg-local-derate-01"
ORFS_ROOT = Path("/mnt/d/OpenROAD/OpenROAD-flow-scripts")
RUNS_DIR = ROOT / "runs"


def valid_instance_name(value: str) -> str:
    """Accept ordinary flat/hierarchical instance names, reject Tcl metacharacters."""
    if not re.fullmatch(r"[A-Za-z0-9_/$\.\-\[\]]+", value):
        raise ValueError("instance name contains unsupported characters")
    return value


TCL_TEMPLATE = r'''set ::env(LIB_FILES) [glob /OpenROAD-flow-scripts/flow/platforms/asap7/lib/NLDM/asap7sc7p5t*RVT*FF*nldm*lib*]
set ::env(REPORTS_DIR) /workspace/agent/cases/jpeg-local-derate-01/visible
set ::env(SKIP_REPORT_METRICS) 1
source /OpenROAD-flow-scripts/flow/scripts/util.tcl
source /OpenROAD-flow-scripts/flow/scripts/read_liberty.tcl
read_db /workspace/orfs/flow/results/asap7/jpeg/base/6_final.odb
read_sdc /workspace/orfs/flow/results/asap7/jpeg/base/6_final.sdc
read_spef /workspace/orfs/flow/results/asap7/jpeg/base/6_final.spef
source /OpenROAD-flow-scripts/flow/platforms/asap7/setRC.tcl
source /workspace/agent/cases/jpeg-local-derate-01/hidden/perturbation.tcl

set target __TARGET_INSTANCE__
set target_cell [get_cells $target]
if {[llength $target_cell] != 1} {
  puts "AGENT_ERROR|target instance not found or ambiguous: $target"
  exit 2
}

puts "AGENT_LOCAL_CONE_BEGIN"
puts "AGENT_META|instance|[get_full_name $target_cell]"
set target_lib_cell [get_lib_cells -of_objects $target_cell]
puts "AGENT_META|master|[get_full_name $target_lib_cell]"
puts "AGENT_PINS_BEGIN"
set local_nets {}
foreach pin [get_pins ${target}/*] {
  set pin_name [get_full_name $pin]
  set direction [get_property $pin direction]
  set pin_nets [get_nets -of_objects $pin]
  if {[llength $pin_nets] == 0} {
    puts "AGENT_PIN|$pin_name|$direction|"
  } else {
    foreach pin_net $pin_nets {
      set net_name [get_full_name $pin_net]
      lappend local_nets $net_name
      puts "AGENT_PIN|$pin_name|$direction|$net_name"
    }
  }
}
puts "AGENT_PINS_END"

puts "AGENT_PATHS_JSON_BEGIN"
report_checks -through [get_pins ${target}/*] -path_delay max -path_group reg2reg \
  -endpoint_path_count 4 -format json \
  -fields {capacitance slew fanout net input_pin}
puts "AGENT_PATHS_JSON_END"

puts "AGENT_NET_REPORTS_BEGIN"
foreach net_name [lsort -unique $local_nets] {
  puts "AGENT_NET_BEGIN|$net_name"
  report_net -digits 3 $net_name
  puts "AGENT_NET_END|$net_name"
}
puts "AGENT_NET_REPORTS_END"
puts "AGENT_LOCAL_CONE_END"
exit
'''


def extract_between(text: str, begin: str, end: str) -> str | None:
    match = re.search(
        re.escape(begin) + r"\s*(.*?)\s*" + re.escape(end), text, flags=re.DOTALL
    )
    return match.group(1) if match else None


def to_ps(value: Any) -> float | None:
    try:
        return round(float(value) * 1.0e12, 3)
    except (TypeError, ValueError):
        return None


def to_ff(value: Any) -> float | None:
    try:
        return round(float(value) * 1.0e15, 3)
    except (TypeError, ValueError):
        return None


def parse_tagged_metadata(raw_report: str) -> tuple[dict[str, str], list[dict[str, str | None]]]:
    metadata: dict[str, str] = {}
    pins: list[dict[str, str | None]] = []
    for line in raw_report.splitlines():
        if line.startswith("AGENT_META|"):
            _, key, value = line.split("|", 2)
            metadata[key] = value
        elif line.startswith("AGENT_PIN|"):
            _, name, direction, net = line.split("|", 3)
            pins.append({"pin": name, "direction": direction, "net": net or None})
    return metadata, pins


def parse_paths(raw_report: str) -> tuple[dict[str, Any] | None, str | None]:
    block = extract_between(raw_report, "AGENT_PATHS_JSON_BEGIN", "AGENT_PATHS_JSON_END")
    if block is None:
        return None, "path report delimiters not found"
    try:
        return json.loads(block), None
    except json.JSONDecodeError as error:
        return None, f"OpenROAD JSON parsing failed: {error.msg} (line {error.lineno})"


def point_brief(point: dict[str, Any]) -> dict[str, Any]:
    """Keep topology and local timing data while avoiding whole-path token bloat."""
    return {
        key: point[key]
        for key in ("instance", "cell", "pin", "net")
        if point.get(key) not in (None, "")
    }


def summarize_one_path(check: dict[str, Any], target: str) -> dict[str, Any]:
    source_path = check.get("source_path", [])
    target_indices = [
        index
        for index, point in enumerate(source_path)
        if point.get("instance") == target
    ]
    summary: dict[str, Any] = {
        "startpoint": check.get("startpoint"),
        "endpoint": check.get("endpoint"),
        "slack_ps": to_ps(check.get("slack")),
        "data_arrival_ps": to_ps(check.get("data_arrival_time")),
        "required_time_ps": to_ps(check.get("required_time")),
    }
    if not target_indices:
        summary["target_on_data_path"] = False
        return summary

    first_index, last_index = target_indices[0], target_indices[-1]
    first_point, last_point = source_path[first_index], source_path[last_index]
    through: dict[str, Any] = {
        "input_point": point_brief(first_point),
        "output_point": point_brief(last_point),
        "input_arrival_ps": to_ps(first_point.get("arrival")),
        "output_arrival_ps": to_ps(last_point.get("arrival")),
        "input_slew_ps": to_ps(first_point.get("slew")),
        "output_slew_ps": to_ps(last_point.get("slew")),
        "output_load_capacitance_fF": to_ff(last_point.get("capacitance")),
    }
    input_arrival = to_ps(first_point.get("arrival"))
    output_arrival = to_ps(last_point.get("arrival"))
    if input_arrival is not None and output_arrival is not None:
        through["cell_arc_delay_ps"] = round(output_arrival - input_arrival, 3)
    if first_index > 0:
        through["immediate_upstream"] = point_brief(source_path[first_index - 1])
    if last_index + 1 < len(source_path):
        next_point = source_path[last_index + 1]
        through["immediate_downstream"] = point_brief(next_point)
        net_delay = to_ps(next_point.get("arrival"))
        if output_arrival is not None and net_delay is not None:
            through["next_net_delay_ps"] = round(net_delay - output_arrival, 3)
    summary["target_on_data_path"] = True
    summary["through_target"] = through
    return summary


def summarize_paths(paths: dict[str, Any] | None, target: str) -> list[dict[str, Any]]:
    if not paths:
        return []
    return [
        summarize_one_path(check, target)
        for check in paths.get("checks", [])
    ]


def parse_net_reports(raw_report: str) -> dict[str, dict[str, Any]]:
    reports: dict[str, dict[str, Any]] = {}
    pattern = re.compile(
        r"AGENT_NET_BEGIN\|([^\n]+)\n(.*?)AGENT_NET_END\|\1", re.DOTALL
    )
    for match in pattern.finditer(raw_report):
        net_name, block = match.group(1), match.group(2)
        pin_cap = re.search(r"^\s*Pin capacitance:\s*(.+)$", block, re.MULTILINE)
        wire_cap = re.search(r"^\s*Wire capacitance:\s*(.+)$", block, re.MULTILINE)
        total_cap = re.search(r"^\s*Total capacitance:\s*(.+)$", block, re.MULTILINE)
        driver_count = re.search(r"^\s*Number of drivers:\s*(\d+)$", block, re.MULTILINE)
        load_count = re.search(r"^\s*Number of loads:\s*(\d+)$", block, re.MULTILINE)
        driver_block = extract_between(block, "Driver pins", "Load pins") or ""
        load_block = block.split("Load pins", 1)[1] if "Load pins" in block else ""
        pin_pattern = re.compile(r"^\s*(\S+)\s+(input|output)\s+\(([^)]+)\)", re.MULTILINE)
        reports[net_name] = {
            "driver_count": int(driver_count.group(1)) if driver_count else None,
            "load_count": int(load_count.group(1)) if load_count else None,
            "pin_capacitance": pin_cap.group(1).strip() if pin_cap else None,
            "wire_capacitance": wire_cap.group(1).strip() if wire_cap else None,
            "total_capacitance": total_cap.group(1).strip() if total_cap else None,
            "driver_pins": [
                {"pin": pin, "direction": direction, "cell": cell}
                for pin, direction, cell in pin_pattern.findall(driver_block)
            ],
            "load_pins": [
                {"pin": pin, "direction": direction, "cell": cell}
                for pin, direction, cell in pin_pattern.findall(load_block)
            ],
        }
    return reports


def main() -> None:
    target = sys.argv[1] if len(sys.argv) > 1 else "u29729"
    if len(sys.argv) > 2:
        raise SystemExit("Usage: python3 src/inspect_local_cone.py [instance]")
    target = valid_instance_name(target)

    run_id = datetime.now().strftime("inspect-cone-%Y%m%d-%H%M%S")
    run_dir = RUNS_DIR / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    tcl_path = run_dir / "inspect_local_cone.tcl"
    raw_log_path = run_dir / "raw_openroad.log"
    observation_path = run_dir / "local_cone.json"
    tcl_path.write_text(TCL_TEMPLATE.replace("__TARGET_INSTANCE__", target), encoding="utf-8")

    command = [
        "docker", "run", "--rm",
        "-u", f"{subprocess.check_output(['id', '-u'], text=True).strip()}:{subprocess.check_output(['id', '-g'], text=True).strip()}",
        "-v", f"{ORFS_ROOT}:/workspace/orfs",
        "-v", f"{ROOT}:/workspace/agent",
        "-w", "/workspace/agent",
        "openroad/orfs",
        "bash", "-lc",
        f"source /OpenROAD-flow-scripts/env.sh && openroad -exit /workspace/agent/runs/{run_id}/inspect_local_cone.tcl",
    ]
    completed = subprocess.run(command, text=True, capture_output=True)
    raw_report = completed.stdout + completed.stderr
    raw_log_path.write_text(raw_report, encoding="utf-8")

    metadata, pins = parse_tagged_metadata(raw_report)
    paths, path_parse_error = parse_paths(raw_report)
    observation = {
        "case_id": CASE_ID,
        "run_id": run_id,
        "status": "ok" if completed.returncode == 0 and not path_parse_error else "error",
        "target_instance": target,
        "read_only_contract": {
            "reference_odb_modified": False,
            "automatic_repair_invoked": False,
            "hidden_derate_exposed_to_agent": False,
        },
        "instance": metadata,
        "connected_pins": pins,
        "local_max_path_summaries": summarize_paths(paths, target),
        "connected_net_summaries": parse_net_reports(raw_report),
        "parse_error": path_parse_error,
        "raw_log": str(raw_log_path.relative_to(ROOT)),
    }
    observation_path.write_text(json.dumps(observation, indent=2), encoding="utf-8")
    print(json.dumps(observation, indent=2))


if __name__ == "__main__":
    main()
