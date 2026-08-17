#!/usr/bin/env python3
import json
import re
import subprocess
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CASE_ID = "jpeg-local-derate-01"
CASE_DIR = ROOT / "cases" / CASE_ID
ORFS_ROOT = Path("/mnt/d/OpenROAD/OpenROAD-flow-scripts")
RUNS_DIR = ROOT / "runs"

TCL = r'''set ::env(LIB_FILES) [glob /OpenROAD-flow-scripts/flow/platforms/asap7/lib/NLDM/asap7sc7p5t*RVT*FF*nldm*lib*]
set ::env(REPORTS_DIR) /workspace/agent/cases/jpeg-local-derate-01/visible
set ::env(SKIP_REPORT_METRICS) 1
source /OpenROAD-flow-scripts/flow/scripts/util.tcl
source /OpenROAD-flow-scripts/flow/scripts/read_liberty.tcl
read_db /workspace/orfs/flow/results/asap7/jpeg/base/6_final.odb
read_sdc /workspace/orfs/flow/results/asap7/jpeg/base/6_final.sdc
read_spef /workspace/orfs/flow/results/asap7/jpeg/base/6_final.spef
source /OpenROAD-flow-scripts/flow/platforms/asap7/setRC.tcl
source /workspace/agent/cases/jpeg-local-derate-01/hidden/perturbation.tcl
puts "AGENT_OBSERVATION_BEGIN"
report_wns
report_tns
report_checks -path_delay max -path_group reg2reg -endpoint_path_count 5 -format full_clock_expanded
puts "AGENT_OBSERVATION_END"
exit
'''


def extract_paths(report: str) -> list[dict]:
    starts = re.findall(r"Startpoint: (.+?) \(", report)
    ends = re.findall(r"Endpoint: (.+?) \(", report)
    slacks = re.findall(r"\n\s*(-?\d+\.\d+)\s+slack \((?:MET|VIOLATED)\)", report)
    return [
        {"startpoint": start, "endpoint": end, "slack_ps": float(slack)}
        for start, end, slack in zip(starts, ends, slacks)
    ]


def main() -> None:
    run_id = datetime.now().strftime("observe-%Y%m%d-%H%M%S")
    run_dir = RUNS_DIR / run_id
    run_dir.mkdir(parents=True, exist_ok=False)

    tcl_path = run_dir / "observe_state.tcl"
    raw_log_path = run_dir / "raw_openroad.log"
    observation_path = run_dir / "observation.json"
    tcl_path.write_text(TCL, encoding="utf-8")

    command = [
        "docker", "run", "--rm",
        "-u", f"{subprocess.check_output(['id', '-u'], text=True).strip()}:{subprocess.check_output(['id', '-g'], text=True).strip()}",
        "-v", f"{ORFS_ROOT}:/workspace/orfs",
        "-v", f"{ROOT}:/workspace/agent",
        "-w", "/workspace/agent",
        "openroad/orfs",
        "bash", "-lc",
        f"source /OpenROAD-flow-scripts/env.sh && openroad -exit /workspace/agent/runs/{run_id}/observe_state.tcl",
    ]
    completed = subprocess.run(command, text=True, capture_output=True)
    raw_report = completed.stdout + completed.stderr
    raw_log_path.write_text(raw_report, encoding="utf-8")

    wns = re.search(r"wns max\s+(-?\d+\.\d+)", raw_report)
    tns = re.search(r"tns max\s+(-?\d+\.\d+)", raw_report)
    observation = {
        "case_id": CASE_ID,
        "run_id": run_id,
        "status": "ok" if completed.returncode == 0 else "error",
        "qor": {
            "wns_ps": float(wns.group(1)) if wns else None,
            "tns_ps": float(tns.group(1)) if tns else None,
        },
        "top_reg2reg_paths": extract_paths(raw_report),
        "raw_log": str(raw_log_path.relative_to(ROOT)),
    }
    observation_path.write_text(json.dumps(observation, indent=2), encoding="utf-8")
    print(json.dumps(observation, indent=2))


if __name__ == "__main__":
    main()
