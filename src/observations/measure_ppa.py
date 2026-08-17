#!/usr/bin/env python3
"""Read-only PPA measurement for a state-bound post-route ECO snapshot.

Power is reported only when OpenROAD can compute it under the loaded design
context. The output deliberately marks power as non-comparable if no valid
numeric total is available; it never invents switching activity.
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
ORFS = Path("/mnt/d/OpenROAD/OpenROAD-flow-scripts")
RUNS = ROOT / "runs"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def parse_timing(text: str, key: str) -> float | None:
    # In this OpenROAD build report_wns/report_tns print a report but return an
    # empty Tcl string, so AGENT_PPA markers alone cannot carry the numeric value.
    marker = re.search(rf"AGENT_PPA\|{re.escape(key)}\|([-+0-9.eE]+)", text)
    if marker:
        return float(marker.group(1))
    match = re.search(rf"^{re.escape(key)} max\s+([-+0-9.eE]+)", text, re.MULTILINE)
    return float(match.group(1)) if match else None


def parse_exact_setup_slack(text: str) -> tuple[float | None, str | None]:
    """Parse the single worst reg2reg setup path in ps without report_wns clipping."""
    try:
        payload = text.split("AGENT_EXACT_SETUP_JSON_BEGIN", 1)[1].split("AGENT_EXACT_SETUP_JSON_END", 1)[0].strip()
        checks = json.loads(payload).get("checks", [])
        if len(checks) != 1:
            return None, "report_checks JSON contained no single reg2reg path"
        return float(checks[0]["slack"]) * 1e12, None
    except (IndexError, json.JSONDecodeError, KeyError, TypeError, ValueError) as error:
        return None, f"report_checks JSON parse failed: {error}"


def parse_power(text: str) -> dict[str, float | None]:
    # report_power prints Watts in a fixed four-column table. The first Total
    # line is sufficient under identical loaded libraries/activity assumptions.
    match = re.search(
        r"^Total\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)\s+([-+0-9.eE]+)",
        text,
        re.MULTILINE,
    )
    if not match:
        return {"internal_w": None, "switching_w": None, "leakage_w": None, "total_w": None}
    return {
        "internal_w": float(match.group(1)),
        "switching_w": float(match.group(2)),
        "leakage_w": float(match.group(3)),
        "total_w": float(match.group(4)),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Measure timing/area/utilization and available power for an ECO ODB snapshot.")
    parser.add_argument("--state", required=True, help="Path relative to project root or absolute ODB path")
    args = parser.parse_args()
    case = load_case()
    state = Path(args.state)
    state = state if state.is_absolute() else ROOT / state
    if not state.is_file():
        raise SystemExit(f"error: state ODB not found: {state}")
    run_id = datetime.now().strftime("measure-ppa-%Y%m%d-%H%M%S")
    run_dir = RUNS / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    tcl = run_dir / "measure_ppa.tcl"
    tcl.write_text(
        f'''set ::env(LIB_FILES) [glob /OpenROAD-flow-scripts/flow/platforms/asap7/lib/NLDM/asap7sc7p5t*RVT*FF*nldm*lib*]
set ::env(REPORTS_DIR) /workspace/agent/runs/{run_id}
set ::env(SKIP_REPORT_METRICS) 1
source /OpenROAD-flow-scripts/flow/scripts/util.tcl
source /OpenROAD-flow-scripts/flow/scripts/read_liberty.tcl
read_db /workspace/agent/{state.resolve().relative_to(ROOT.resolve())}
{timing_setup_tcl(case)}
puts "AGENT_PPA|wns|[report_wns]"
puts "AGENT_PPA|tns|[report_tns]"
puts "AGENT_EXACT_SETUP_JSON_BEGIN"
report_checks -path_delay max -path_group reg2reg -endpoint_path_count 1 -format json -digits 6
puts "AGENT_EXACT_SETUP_JSON_END"
puts "AGENT_PPA|AREA_BEGIN"
report_design_area
puts "AGENT_PPA|AREA_END"
if {{[catch {{report_power}} power_error]}} {{
  puts "AGENT_PPA|power_status|unavailable"
  puts "AGENT_PPA|power_error|$power_error"
}} else {{
  puts "AGENT_PPA|power_status|reported"
}}
exit
''',
        encoding="utf-8",
    )
    uid = subprocess.check_output(["id", "-u"], text=True).strip()
    gid = subprocess.check_output(["id", "-g"], text=True).strip()
    command = [
        "docker", "run", "--rm", "-u", f"{uid}:{gid}",
        "-v", f"{ORFS}:/workspace/orfs", "-v", f"{ROOT}:/workspace/agent",
        "-w", "/workspace/agent", "openroad/orfs", "bash", "-lc",
        f"source /OpenROAD-flow-scripts/env.sh && openroad -exit /workspace/agent/runs/{run_id}/measure_ppa.tcl",
    ]
    completed = subprocess.run(command, text=True, capture_output=True)
    raw = completed.stdout + completed.stderr
    raw_path = run_dir / "raw_openroad.log"
    raw_path.write_text(raw, encoding="utf-8")
    area_section = re.search(r"AGENT_PPA\|AREA_BEGIN(.*?)AGENT_PPA\|AREA_END", raw, re.DOTALL)
    area_match = re.search(r"Design area\s+([0-9.]+)\s+um\^2\s+([0-9.]+)% utilization", area_section.group(1) if area_section else "")
    power_status = re.search(r"AGENT_PPA\|power_status\|([^\n\r]+)", raw)
    exact_slack_ps, exact_parse_error = parse_exact_setup_slack(raw)
    result: dict[str, Any] = {
        "status": "ok" if completed.returncode == 0 and exact_parse_error is None else "error",
        "operation": "measure_ppa",
        "case_id": case_id(case),
        "state": {"path": str(state.resolve().relative_to(ROOT.resolve())), "sha256": sha256(state)},
        "qor": {
            "wns_ps": parse_timing(raw, "wns"),
            "tns_ps": parse_timing(raw, "tns"),
            "wns_basis": "violation_summary_report_wns; clipped at zero after closure",
            "tns_basis": "violation_summary_report_tns; clipped at zero after closure",
            "exact_worst_setup_slack_ps": exact_slack_ps,
            "exact_worst_setup_slack_parse_error": exact_parse_error,
            "exact_worst_setup_slack_basis": "single worst reg2reg report_checks -path_delay max path",
        },
        "area": {
            "design_area_um2": float(area_match.group(1)) if area_match else None,
            "utilization_percent": float(area_match.group(2)) if area_match else None,
        },
        "power": {
            "status": "reported" if parse_power(raw)["total_w"] is not None else "unavailable",
            **parse_power(raw),
            "note": "Power is comparable only under identical loaded activity/corner assumptions. report_power values are vectorless unless explicit activity is loaded; compare deltas cautiously.",
        },
        "raw_log": str(raw_path.relative_to(ROOT)),
        "read_only_contract": {"state_odb_modified": False, "reference_odb_modified": False, "automatic_repair_invoked": False},
    }
    print(json.dumps(result, indent=2))
    if completed.returncode != 0:
        raise SystemExit(completed.returncode)


if __name__ == "__main__":
    main()
