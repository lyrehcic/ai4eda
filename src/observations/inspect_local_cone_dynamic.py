#!/usr/bin/env python3
"""Read-only compact local-cone observer for an arbitrary current episode ODB."""

import argparse
import hashlib
import json
import re
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any

from runtime.case_runtime import load_case, timing_setup_tcl

ROOT = Path(__file__).resolve().parents[2]
ORFS_ROOT = Path("/mnt/d/OpenROAD/OpenROAD-flow-scripts")
RUNS_DIR = ROOT / "runs"
INSTANCE_RE = re.compile(r"[A-Za-z0-9_/$\.\-\[\]]+")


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


def to_ff(value: Any) -> float | None:
    try:
        return round(float(value) * 1e15, 3)
    except (TypeError, ValueError):
        return None


def point_brief(point: dict[str, Any]) -> dict[str, Any]:
    return {key: point[key] for key in ("instance", "cell", "pin", "net") if point.get(key) not in (None, "")}


def path_summaries(paths: dict[str, Any], target: str) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for check in paths.get("checks", []):
        summary: dict[str, Any] = {
            "startpoint": check.get("startpoint"),
            "endpoint": check.get("endpoint"),
            "slack_ps": to_ps(check.get("slack")),
            "data_arrival_ps": to_ps(check.get("data_arrival_time")),
            "required_time_ps": to_ps(check.get("required_time")),
        }
        source = check.get("source_path", [])
        indices = [index for index, point in enumerate(source) if point.get("instance") == target]
        if not indices:
            summary["target_on_data_path"] = False
            result.append(summary)
            continue
        first, last = indices[0], indices[-1]
        input_point, output_point = source[first], source[last]
        input_arrival, output_arrival = to_ps(input_point.get("arrival")), to_ps(output_point.get("arrival"))
        through: dict[str, Any] = {
            "input_point": point_brief(input_point),
            "output_point": point_brief(output_point),
            "input_arrival_ps": input_arrival,
            "output_arrival_ps": output_arrival,
            "input_slew_ps": to_ps(input_point.get("slew")),
            "output_slew_ps": to_ps(output_point.get("slew")),
            "output_load_capacitance_fF": to_ff(output_point.get("capacitance")),
        }
        if input_arrival is not None and output_arrival is not None:
            through["cell_arc_delay_ps"] = round(output_arrival - input_arrival, 3)
        if first > 0:
            through["immediate_upstream"] = point_brief(source[first - 1])
        if last + 1 < len(source):
            downstream = source[last + 1]
            through["immediate_downstream"] = point_brief(downstream)
            downstream_arrival = to_ps(downstream.get("arrival"))
            if output_arrival is not None and downstream_arrival is not None:
                through["next_net_delay_ps"] = round(downstream_arrival - output_arrival, 3)
        summary["target_on_data_path"] = True
        summary["through_target"] = through
        result.append(summary)
    return result


def net_summaries(raw: str) -> dict[str, dict[str, Any]]:
    output: dict[str, dict[str, Any]] = {}
    pattern = re.compile(r"AGENT_NET_BEGIN\|([^\n]+)\n(.*?)AGENT_NET_END\|\1", re.DOTALL)
    pin_pattern = re.compile(r"^\s*(\S+)\s+(input|output)\s+\(([^)]+)\)", re.MULTILINE)
    for match in pattern.finditer(raw):
        net, block = match.group(1), match.group(2)
        count = lambda label: re.search(rf"^\s*Number of {label}:\s*(\d+)$", block, re.MULTILINE)
        value = lambda label: re.search(rf"^\s*{label}:\s*(.+)$", block, re.MULTILINE)
        driver_text = extract_between(block, "Driver pins", "Load pins")
        load_text = block.split("Load pins", 1)[1] if "Load pins" in block else ""
        drivers = [{"pin": pin, "direction": direction, "cell": cell} for pin, direction, cell in pin_pattern.findall(driver_text)]
        loads = [{"pin": pin, "direction": direction, "cell": cell} for pin, direction, cell in pin_pattern.findall(load_text)]
        drivers_match, loads_match = count("drivers"), count("loads")
        output[net] = {
            "driver_count": int(drivers_match.group(1)) if drivers_match else None,
            "load_count": int(loads_match.group(1)) if loads_match else None,
            "wire_capacitance": value("Wire capacitance").group(1).strip() if value("Wire capacitance") else None,
            "total_capacitance": value("Total capacitance").group(1).strip() if value("Total capacitance") else None,
            "driver_pins": drivers,
            "load_pins": loads,
        }
    return output


def main() -> None:
    parser = argparse.ArgumentParser(description="Observe a local timing cone in a current episode ODB.")
    parser.add_argument("--instance", required=True)
    parser.add_argument("--state", required=True)
    args = parser.parse_args()
    case = load_case()
    if not INSTANCE_RE.fullmatch(args.instance):
        raise SystemExit("error: --instance contains unsupported characters")
    state_path = Path(args.state)
    state_path = state_path if state_path.is_absolute() else ROOT / state_path
    state_path = state_path.resolve()
    if not state_path.is_file():
        raise SystemExit(f"error: state ODB not found: {state_path}")
    state_relative = project_relative(state_path)

    run_id = datetime.now().strftime("inspect-cone-%Y%m%d-%H%M%S")
    run_dir = RUNS_DIR / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    tcl_path, raw_log_path, json_path = run_dir / "inspect_local_cone.tcl", run_dir / "raw_openroad.log", run_dir / "local_cone.json"
    tcl_path.write_text(
        f'''set ::env(LIB_FILES) [glob /OpenROAD-flow-scripts/flow/platforms/asap7/lib/NLDM/asap7sc7p5t*RVT*FF*nldm*lib*]
set ::env(REPORTS_DIR) /workspace/agent/runs/{run_id}
set ::env(SKIP_REPORT_METRICS) 1
source /OpenROAD-flow-scripts/flow/scripts/util.tcl
source /OpenROAD-flow-scripts/flow/scripts/read_liberty.tcl
read_db /workspace/agent/{state_relative}
{timing_setup_tcl(case)}
set target [get_cells {args.instance}]
if {{[llength $target] != 1}} {{ puts "AGENT_ERROR|target instance not found or ambiguous"; exit 2 }}
set target_lib_cell [get_lib_cells -of_objects $target]
puts "AGENT_META|instance|[get_full_name $target]"
puts "AGENT_META|master_full|[get_full_name $target_lib_cell]"
puts "AGENT_PINS_BEGIN"
set local_nets {{}}
foreach pin [get_pins {args.instance}/*] {{
  set pin_nets [get_nets -of_objects $pin]
  if {{[llength $pin_nets] == 0}} {{ puts "AGENT_PIN|[get_full_name $pin]|[get_property $pin direction]|" }}
  foreach pin_net $pin_nets {{
    set net_name [get_full_name $pin_net]
    lappend local_nets $net_name
    puts "AGENT_PIN|[get_full_name $pin]|[get_property $pin direction]|$net_name"
  }}
}}
puts "AGENT_PINS_END"
puts "AGENT_PATHS_JSON_BEGIN"
report_checks -through [get_pins {args.instance}/*] -path_delay max -path_group reg2reg -endpoint_path_count 4 -format json -fields {{capacitance slew fanout net input_pin}}
puts "AGENT_PATHS_JSON_END"
puts "AGENT_NET_REPORTS_BEGIN"
foreach net_name [lsort -unique $local_nets] {{ puts "AGENT_NET_BEGIN|$net_name"; report_net -digits 3 $net_name; puts "AGENT_NET_END|$net_name" }}
puts "AGENT_NET_REPORTS_END"
exit
''', encoding="utf-8")

    uid = subprocess.check_output(["id", "-u"], text=True).strip()
    gid = subprocess.check_output(["id", "-g"], text=True).strip()
    command = ["docker", "run", "--rm", "-u", f"{uid}:{gid}", "-v", f"{ORFS_ROOT}:/workspace/orfs", "-v", f"{ROOT}:/workspace/agent", "-w", "/workspace/agent", "openroad/orfs", "bash", "-lc", f"source /OpenROAD-flow-scripts/env.sh && openroad -exit /workspace/agent/runs/{run_id}/inspect_local_cone.tcl"]
    completed = subprocess.run(command, text=True, capture_output=True)
    raw = completed.stdout + completed.stderr
    raw_log_path.write_text(raw, encoding="utf-8")

    metadata: dict[str, str] = {}
    pins: list[dict[str, str | None]] = []
    for line in raw.splitlines():
        if line.startswith("AGENT_META|"):
            _, key, value = line.split("|", 2)
            metadata[key] = value
        elif line.startswith("AGENT_PIN|"):
            _, pin, direction, net = line.split("|", 3)
            pins.append({"pin": pin, "direction": direction, "net": net or None})
    paths_block = extract_between(raw, "AGENT_PATHS_JSON_BEGIN", "AGENT_PATHS_JSON_END")
    try:
        paths = json.loads(paths_block)
        parse_error = None
    except json.JSONDecodeError as error:
        paths, parse_error = {}, f"OpenROAD path JSON parse failed: {error.msg}"
    result = {
        "run_id": run_id,
        "status": "ok" if completed.returncode == 0 and parse_error is None else "error",
        "read_only_contract": {"state_odb_modified": False, "reference_odb_modified": False, "automatic_repair_invoked": False},
        "state": {"path": state_relative, "sha256": sha256(state_path)},
        "target_instance": args.instance,
        "instance": {"name": metadata.get("instance", args.instance), "master_full": metadata.get("master_full"), "master": metadata.get("master_full", "").rsplit("/", 1)[-1] or None},
        "connected_pins": pins,
        "local_max_path_summaries": path_summaries(paths, args.instance),
        "connected_net_summaries": net_summaries(raw),
        "parse_error": parse_error,
        "raw_log": str(raw_log_path.relative_to(ROOT)),
    }
    json_path.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))
    if completed.returncode != 0:
        raise SystemExit(completed.returncode)


if __name__ == "__main__":
    main()
