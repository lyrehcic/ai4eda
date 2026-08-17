"""PRIVATE, non-benchmark diagnostic for OpenROAD native buffer/unbuffer semantics.

This script intentionally invokes repair_timing only to inspect the native
implementation of its `buffer` and `unbuffer` transforms in a disposable
OpenROAD session.  It is NOT an agent action, NOT a benchmark oracle, and
MUST NOT be used to score any formal episode.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
from datetime import datetime
from pathlib import Path


ROOT = Path(__file__).resolve().parent
ORFS = Path("/mnt/d/OpenROAD/OpenROAD-flow-scripts")
BASE_ODB = ORFS / "flow/results/asap7/jpeg/base/6_final.odb"
BASE_DEF = ORFS / "flow/results/asap7/jpeg/base/6_final.def"
PRIVATE = ROOT / "oracle_workspace" / "private_native_repair_semantics"
SEED = ["u29720", "u29722", "u29729", "u29730", "u29731", "u29732"]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def def_locations(text: str) -> dict[str, tuple[float, float]]:
    locations: dict[str, tuple[float, float]] = {}
    for match in re.finditer(r"^\s*-\s+(\S+)\s+\S+(.*?);", text, flags=re.MULTILINE | re.DOTALL):
        placed = re.search(r"\+\s+(?:PLACED|FIXED)\s+\(\s*(-?\d+)\s+(-?\d+)\s+\)", match.group(2))
        if placed:
            locations[match.group(1)] = (int(placed.group(1)) / 1000.0, int(placed.group(2)) / 1000.0)
    return locations


def select_seed_cells() -> list[str]:
    """Use existing critical-cluster seed names only; never print them."""
    text = BASE_DEF.read_text(encoding="utf-8", errors="ignore")
    locations = def_locations(text)
    return [name for name in SEED if name in locations][:2]


def metric(log: str, marker: str) -> float | None:
    section = re.search(rf"NATIVE\|{marker}\s*\r?\n(.*?)(?=NATIVE\||\Z)", log, re.DOTALL)
    if not section:
        return None
    match = re.search(r"(?:wns|tns)\s+(?:max\s+)?([-+]?\d+(?:\.\d+)?)", section.group(1), re.IGNORECASE)
    return float(match.group(1)) if match else None


def counter(log: str, marker: str) -> int | None:
    match = re.search(rf"NATIVE\|{marker}\s+(\d+)", log)
    return int(match.group(1)) if match else None


def section_line_count(log: str, begin: str, end: str) -> int:
    match = re.search(rf"NATIVE\|{begin}\s*\r?\n(.*?)NATIVE\|{end}", log, re.DOTALL)
    if not match:
        return -1
    return len([line for line in match.group(1).splitlines() if line.strip() and not line.startswith("[WARNING")])


def tcl(seed_cells: list[str], factor: float) -> str:
    cells = " ".join(seed_cells)
    return f'''set ::env(LIB_FILES) [glob /OpenROAD-flow-scripts/flow/platforms/asap7/lib/NLDM/asap7sc7p5t*RVT*FF*nldm*lib*]
set ::env(REPORTS_DIR) /workspace/agent/oracle_workspace/private_native_repair_semantics/reports
set ::env(SKIP_REPORT_METRICS) 1
source /OpenROAD-flow-scripts/flow/scripts/util.tcl
source /OpenROAD-flow-scripts/flow/scripts/read_liberty.tcl
read_db /workspace/orfs/flow/results/asap7/jpeg/base/6_final.odb
read_sdc /workspace/orfs/flow/results/asap7/jpeg/base/6_final.sdc
source /OpenROAD-flow-scripts/flow/platforms/asap7/setRC.tcl
remove_fillers
estimate_parasitics -placement
set seed_cells [get_cells {{{cells}}}]
set_timing_derate -late -cell_delay {factor} $seed_cells
puts "NATIVE|SETUP_READY"
puts "NATIVE|BASE_WNS"
report_wns
puts "NATIVE|BASE_TNS"
report_tns

# Native insertion only: an isolated semantic probe, never a benchmark action.
puts "NATIVE|BUFFER_BEGIN"
repair_timing -setup -sequence buffer
puts "NATIVE|BUFFER_DONE"
detailed_placement -max_displacement 5
check_placement
estimate_parasitics -placement
puts "NATIVE|INSERTED_WNS"
report_wns
puts "NATIVE|INSERTED_TNS"
report_tns

# Restore the injected derate so native unbuffer can assess whether the added
# buffer is removable under the clean timing objective.
set_timing_derate -late -cell_delay 1.0 $seed_cells
estimate_parasitics -placement
puts "NATIVE|UNBUFFER_BEGIN"
repair_timing -setup -sequence unbuffer
puts "NATIVE|UNBUFFER_DONE"
detailed_placement -max_displacement 5
check_placement
estimate_parasitics -placement
puts "NATIVE|REMOVED_WNS"
report_wns
puts "NATIVE|REMOVED_TNS"
report_tns
puts "NATIVE|FLOATING_BEGIN"
report_floating_nets
puts "NATIVE|FLOATING_END"
puts "NATIVE|OVERDRIVEN_BEGIN"
report_overdriven_nets
puts "NATIVE|OVERDRIVEN_END"
exit
'''


def main() -> None:
    private_dir = PRIVATE / datetime.now().strftime("native-%Y%m%d-%H%M%S")
    private_dir.mkdir(parents=True, exist_ok=False)
    (private_dir / "reports").mkdir()
    seed_cells = select_seed_cells()
    if len(seed_cells) != 2:
        raise RuntimeError("private native semantic probe could not select two placed seed cells")
    script = private_dir / "native_semantics.tcl"
    script.write_text(tcl(seed_cells, 1.25), encoding="utf-8")
    command = [
        "docker", "run", "--rm", "-u", f"{os.getuid()}:{os.getgid()}",
        "-v", f"{ORFS}:/workspace/orfs", "-v", f"{ROOT}:/workspace/agent",
        "-w", "/workspace/agent", "openroad/orfs", "bash", "-lc",
        f"source /OpenROAD-flow-scripts/env.sh && openroad -exit /workspace/agent/{script.relative_to(ROOT)}",
    ]
    completed = subprocess.run(command, cwd=ROOT, text=True, capture_output=True)
    log = completed.stdout + completed.stderr
    (private_dir / "native_semantics.log").write_text(log, encoding="utf-8")
    result = {
        "status": "ok" if completed.returncode == 0 else "error",
        "operation": "private_nonbenchmark_native_repair_buffer_semantics",
        "agent_visibility": "hidden",
        "benchmark_eligibility": "excluded; diagnostic invokes repair_timing",
        "reference_odb_sha256": sha256(BASE_ODB),
        "qor_ps": {
            "derated_base_wns": metric(log, "BASE_WNS"),
            "derated_base_tns": metric(log, "BASE_TNS"),
            "after_native_buffer_wns": metric(log, "INSERTED_WNS"),
            "after_native_buffer_tns": metric(log, "INSERTED_TNS"),
            "after_native_unbuffer_wns": metric(log, "REMOVED_WNS"),
            "after_native_unbuffer_tns": metric(log, "REMOVED_TNS"),
        },
        "post_unbuffer_connectivity_report_lines": {
            "floating": section_line_count(log, "FLOATING_BEGIN", "FLOATING_END"),
            "overdriven": section_line_count(log, "OVERDRIVEN_BEGIN", "OVERDRIVEN_END"),
        },
        "lifecycle": {
            "setup_ready": "NATIVE|SETUP_READY" in log,
            "native_buffer_done": "NATIVE|BUFFER_DONE" in log,
            "native_unbuffer_done": "NATIVE|UNBUFFER_DONE" in log,
            "floating_report_done": "NATIVE|FLOATING_END" in log,
            "overdriven_report_done": "NATIVE|OVERDRIVEN_END" in log,
        },
        "raw_log_private": str(private_dir / "native_semantics.log"),
        "disclosure": "No seed cell, net, pin, instance or raw repair transform target is emitted.",
    }
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
