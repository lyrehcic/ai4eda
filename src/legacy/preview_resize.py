#!/usr/bin/env python3
import json
import re
import subprocess
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ORFS_ROOT = Path("/mnt/d/OpenROAD/OpenROAD-flow-scripts")
RUNS_DIR = ROOT / "runs"
CASE_ID = "jpeg-local-derate-01"
INSTANCE = "u29729"
TARGET_MASTER = "MAJx3_ASAP7_75t_R"


def metric_values(report: str, name: str) -> list[float]:
    return [float(value) for value in re.findall(rf"{name} max\s+(-?\d+\.\d+)", report)]


def main() -> None:
    run_id = datetime.now().strftime("preview-resize-%Y%m%d-%H%M%S")
    run_dir = RUNS_DIR / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    tcl_path = run_dir / "preview_resize.tcl"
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
puts "========== BASELINE =========="
report_wns
report_tns
puts "========== PREVIEW_ACTION =========="
puts "replace_cell {INSTANCE} {TARGET_MASTER}"
replace_cell {INSTANCE} {TARGET_MASTER}
remove_fillers
detailed_placement -max_displacement 5

after 0
puts "========== CANDIDATE =========="
report_wns
report_tns
check_placement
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
        f"source /OpenROAD-flow-scripts/env.sh && openroad -exit /workspace/agent/runs/{run_id}/preview_resize.tcl",
    ]
    completed = subprocess.run(command, text=True, capture_output=True)
    report = completed.stdout + completed.stderr
    raw_log_path.write_text(report, encoding="utf-8")

    wns = metric_values(report, "wns")
    tns = metric_values(report, "tns")
    result = {
        "case_id": CASE_ID,
        "run_id": run_id,
        "action": {
            "type": "resize_cell",
            "instance": INSTANCE,
            "target_master": TARGET_MASTER,
        },
        "status": "ok" if completed.returncode == 0 else "error",
        "fidelity_note": "Preview uses detailed-placement legalization and existing routed SPEF. It never performs automatic timing repair; final validation will refresh physical checks separately.",
        "baseline": {"wns_ps": wns[0] if len(wns) > 0 else None, "tns_ps": tns[0] if len(tns) > 0 else None},
        "candidate": {"wns_ps": wns[1] if len(wns) > 1 else None, "tns_ps": tns[1] if len(tns) > 1 else None},
        "raw_log": str(raw_log_path.relative_to(ROOT)),
    }
    if result["baseline"]["wns_ps"] is not None and result["candidate"]["wns_ps"] is not None:
        result["delta_wns_ps"] = result["candidate"]["wns_ps"] - result["baseline"]["wns_ps"]
    if result["baseline"]["tns_ps"] is not None and result["candidate"]["tns_ps"] is not None:
        result["delta_tns_ps"] = result["candidate"]["tns_ps"] - result["baseline"]["tns_ps"]
    result_path.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))
    if completed.returncode != 0:
        raise SystemExit(completed.returncode)


if __name__ == "__main__":
    main()
