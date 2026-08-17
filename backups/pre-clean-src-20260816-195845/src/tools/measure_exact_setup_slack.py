#!/usr/bin/env python3
"""Measure the exact worst setup-path slack for one immutable or episode ODB.

This tool deliberately does not use ``report_wns`` as the primary quantity:
that command is a violation summary and can display 0.00 after closure.  The
reported value here is parsed from the single worst ``report_checks -path_delay
max`` path under the active case's identical SDC/SPEF/RC setup.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
from datetime import datetime
from pathlib import Path

from runtime.case_runtime import ORFS_ROOT, ROOT, case_id, container_path, load_case, timing_setup_tcl

RUNS = ROOT / "runs"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def project_or_orfs_relative(path: Path) -> str:
    path = path.resolve()
    for base in (ROOT.resolve(), ORFS_ROOT.resolve()):
        try:
            path.relative_to(base)
            return str(path)
        except ValueError:
            pass
    raise ValueError("state ODB must be inside the ECO project or OpenROAD-flow-scripts root")


def main() -> None:
    parser = argparse.ArgumentParser(description="Report exact worst setup-path slack without violation-summary clipping.")
    parser.add_argument("--state", required=True, help="Project-relative, ORFS-relative, or absolute ODB path")
    parser.add_argument("--label", default="state", help="Human-readable measurement label")
    args = parser.parse_args()
    case = load_case()

    state = Path(args.state)
    state = state if state.is_absolute() else (ROOT / state)
    state = state.resolve()
    if not state.is_file():
        raise SystemExit(f"error: state ODB not found: {state}")
    try:
        project_or_orfs_relative(state)
        state_in_container = container_path(state)
    except ValueError as error:
        raise SystemExit(f"error: {error}") from error

    run_id = datetime.now().strftime("exact-setup-slack-%Y%m%d-%H%M%S")
    run_dir = RUNS / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    raw_log = run_dir / "raw_openroad.log"
    report_path = run_dir / "worst_setup_path.json"
    tcl_path = run_dir / "measure_exact_setup_slack.tcl"
    tcl_path.write_text(
        f'''set ::env(LIB_FILES) [glob /OpenROAD-flow-scripts/flow/platforms/asap7/lib/NLDM/asap7sc7p5t*RVT*FF*nldm*lib*]
set ::env(REPORTS_DIR) /workspace/agent/runs/{run_id}
set ::env(SKIP_REPORT_METRICS) 1
source /OpenROAD-flow-scripts/flow/scripts/util.tcl
source /OpenROAD-flow-scripts/flow/scripts/read_liberty.tcl
read_db {state_in_container}
{timing_setup_tcl(case)}
puts "AGENT_EXACT_SETUP_JSON_BEGIN"
report_checks -path_delay max -path_group reg2reg -endpoint_path_count 1 -format json -digits 6
puts "AGENT_EXACT_SETUP_JSON_END"
exit
''',
        encoding="utf-8",
    )
    uid = subprocess.check_output(["id", "-u"], text=True).strip()
    gid = subprocess.check_output(["id", "-g"], text=True).strip()
    command = [
        "docker", "run", "--rm", "-u", f"{uid}:{gid}",
        "-v", f"{ORFS_ROOT}:/workspace/orfs", "-v", f"{ROOT}:/workspace/agent",
        "-w", "/workspace/agent", "openroad/orfs", "bash", "-lc",
        f"source /OpenROAD-flow-scripts/env.sh && openroad -exit /workspace/agent/runs/{run_id}/measure_exact_setup_slack.tcl",
    ]
    completed = subprocess.run(command, text=True, capture_output=True)
    raw = completed.stdout + completed.stderr
    raw_log.write_text(raw, encoding="utf-8")
    begin, end = "AGENT_EXACT_SETUP_JSON_BEGIN", "AGENT_EXACT_SETUP_JSON_END"
    try:
        path_json = raw.split(begin, 1)[1].split(end, 1)[0].strip()
        paths = json.loads(path_json)
        checks = paths.get("checks", [])
        exact_slack_ps = float(checks[0]["slack"]) * 1e12 if len(checks) == 1 else None
        parse_error = None if exact_slack_ps is not None else "report_checks JSON contained no single reg2reg path"
    except (IndexError, json.JSONDecodeError, KeyError, TypeError, ValueError) as error:
        path_json, exact_slack_ps = "", None
        parse_error = f"report_checks JSON parse failed: {error}"
    report_path.write_text(path_json, encoding="utf-8")
    result = {
        "status": "ok" if completed.returncode == 0 and parse_error is None else "error",
        "operation": "measure_exact_setup_slack",
        "label": args.label,
        "case_id": case_id(case),
        "state": {"path": project_or_orfs_relative(state), "sha256": sha256(state)},
        "exact_worst_setup_slack_ps": exact_slack_ps,
        "parse_error": parse_error,
        "measurement_contract": {
            "sta_setup": "active case SDC + SPEF + RC",
            "primary_report": "report_checks -path_delay max -path_group reg2reg -endpoint_path_count 1 -format json -digits 6",
            "report_wns_used_as_primary": False,
            "automatic_repair_invoked": False,
            "state_odb_modified": False,
        },
        "worst_path_report": str(report_path.relative_to(ROOT)),
        "raw_log": str(raw_log.relative_to(ROOT)),
    }
    print(json.dumps(result, indent=2, ensure_ascii=False))
    if result["status"] != "ok":
        raise SystemExit(2)


if __name__ == "__main__":
    main()
