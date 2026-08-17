#!/usr/bin/env python3
import re
import subprocess
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ORFS_ROOT = Path("/mnt/d/OpenROAD/OpenROAD-flow-scripts")
DEF_PATH = ORFS_ROOT / "flow/results/asap7/jpeg/base/6_final.def"
RUNS_DIR = ROOT / "runs"
TARGET_INSTANCE = "u29729"


def find_master(instance: str) -> str:
    pattern = re.compile(rf"^\s*-\s+{re.escape(instance)}\s+(\S+)", re.MULTILINE)
    match = pattern.search(DEF_PATH.read_text(encoding="utf-8", errors="ignore"))
    if not match:
        raise RuntimeError(f"Cannot find instance {instance} in {DEF_PATH}")
    return match.group(1)


def main() -> None:
    master = find_master(TARGET_INSTANCE)
    run_id = datetime.now().strftime("candidate-catalog-%Y%m%d-%H%M%S")
    run_dir = RUNS_DIR / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    tcl_path = run_dir / "inspect_candidates.tcl"
    report_path = run_dir / "candidate_catalog.txt"

    tcl_path.write_text(
        f'''set ::env(LIB_FILES) [glob /OpenROAD-flow-scripts/flow/platforms/asap7/lib/NLDM/asap7sc7p5t*RVT*FF*nldm*lib*]
set ::env(REPORTS_DIR) /workspace/agent/runs/{run_id}
set ::env(SKIP_REPORT_METRICS) 1
source /OpenROAD-flow-scripts/flow/scripts/util.tcl
source /OpenROAD-flow-scripts/flow/scripts/read_liberty.tcl
read_db /workspace/orfs/flow/results/asap7/jpeg/base/6_final.odb

puts "TARGET_INSTANCE={TARGET_INSTANCE}"
puts "TARGET_MASTER={master}"
puts "========== EQUIVALENT CELLS =========="
set target_lib_cell [lindex [get_lib_cells *{master}] 0]
puts "TARGET_LIB_CELL=$target_lib_cell"
report_equiv_cells -all $target_lib_cell

puts "========== USABLE BUFFERS =========="
report_buffers -filtered
exit
''',
        encoding="utf-8",
    )

    command = [
        "docker", "run", "--rm",
        "-u", f"{subprocess.check_output(['id', '-u'], text=True).strip()}:{subprocess.check_output(['id', '-g'], text=True).strip()}",
        "-v", f"{ORFS_ROOT}:/workspace/orfs",
        "-v", f"{ROOT}:/workspace/agent",
        "-w", "/workspace/agent",
        "openroad/orfs",
        "bash", "-lc",
        f"source /OpenROAD-flow-scripts/env.sh && openroad -exit /workspace/agent/runs/{run_id}/inspect_candidates.tcl",
    ]
    completed = subprocess.run(command, text=True, capture_output=True)
    report = completed.stdout + completed.stderr
    report_path.write_text(report, encoding="utf-8")
    print(report)
    if completed.returncode != 0:
        raise SystemExit(completed.returncode)


if __name__ == "__main__":
    main()
