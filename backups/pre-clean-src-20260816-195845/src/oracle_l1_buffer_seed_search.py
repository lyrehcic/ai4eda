#!/usr/bin/env python3
"""PRIVATE repair-first compiler for persistent L1 buffer-fault seed states.

The oracle alone derives concrete branch targets.  It writes a seed ODB only
after proving that: (1) explicit buffer insertions are legal, (2) the final
placement-RC timing is negative, (3) every single explicit buffer removal leaves
a violation, and (4) removing all inserted buffers restores closure.  The agent
receives neither targets nor the oracle records; it starts from the seed ODB.
"""

from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import os
import re
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
ORFS = Path("/mnt/d/OpenROAD/OpenROAD-flow-scripts")
BASE_ODB = ORFS / "flow/results/asap7/jpeg/base/6_final.odb"
BASE_DEF = ORFS / "flow/results/asap7/jpeg/base/6_final.def"
PRIVATE_ROOT = ROOT / "oracle_workspace" / "private_l1_buffer_seed"
SEED_DIR = ROOT / "cases" / "jpeg-l1-buffer-seed-01" / "private"
DEFAULT_SEED = ["u29720", "u29722", "u29729", "u29730", "u29731", "u29732", "u29733", "u29736", "u29737", "u29738", "u29739", "u29740"]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def locations(def_text: str) -> dict[str, tuple[float, float]]:
    result: dict[str, tuple[float, float]] = {}
    for match in re.finditer(r"^\s*-\s+(\S+)\s+\S+(.*?);", def_text, flags=re.MULTILINE | re.DOTALL):
        placed = re.search(r"\+\s+(?:PLACED|FIXED)\s+\(\s*(-?\d+)\s+(-?\d+)\s+\)", match.group(2))
        if placed:
            result[match.group(1)] = (int(placed.group(1)) / 1000.0, int(placed.group(2)) / 1000.0)
    return result


def def_nets(def_text: str) -> list[tuple[str, list[tuple[str, str]]]]:
    section = re.search(r"^NETS\s+\d+\s*;(.*?)^END NETS", def_text, flags=re.MULTILINE | re.DOTALL)
    if not section:
        raise RuntimeError("reference DEF has no NETS section")
    return [
        (match.group(1), re.findall(r"\(\s*(\S+)\s+(\S+)\s*\)", match.group(2)))
        for match in re.finditer(r"^\s*-\s+(\S+)\s+(.*?);", section.group(1), flags=re.MULTILINE | re.DOTALL)
    ]


def templates(seed: list[str], limit: int) -> list[dict[str, Any]]:
    text = BASE_DEF.read_text(encoding="utf-8", errors="ignore")
    placed = locations(text)
    found: list[dict[str, Any]] = []
    used: set[tuple[str, str, str]] = set()
    for net, endpoints in def_nets(text):
        drivers = [(instance, pin) for instance, pin in endpoints if instance in seed and pin == "Y"]
        if len(drivers) != 1 or drivers[0][0] not in placed:
            continue
        driver = drivers[0][0]
        for load, pin in endpoints:
            key = (net, load, pin)
            if load in {driver, "PIN"} or load not in placed or key in used:
                continue
            used.add(key)
            dx, dy = placed[driver]
            lx, ly = placed[load]
            found.append({"load_pin": f"{load}/{pin}", "location": [round((dx + lx) / 2, 3), round((dy + ly) / 2, 3)]})
            if len(found) >= limit:
                return found
    return found


def run_tcl(work: Path, name: str, text: str) -> str:
    tcl = work / f"{name}.tcl"
    tcl.write_text(text, encoding="utf-8")
    command = [
        "docker", "run", "--rm", "-u", f"{os.getuid()}:{os.getgid()}",
        "-v", f"{ORFS}:/workspace/orfs", "-v", f"{ROOT}:/workspace/agent",
        "-w", "/workspace/agent", "openroad/orfs", "bash", "-lc",
        f"source /OpenROAD-flow-scripts/env.sh && openroad -exit /workspace/agent/{tcl.relative_to(ROOT)}",
    ]
    done = subprocess.run(command, cwd=ROOT, text=True, capture_output=True)
    log = done.stdout + done.stderr
    (work / f"{name}.log").write_text(log, encoding="utf-8")
    return log


def values(log: str) -> list[float]:
    return [float(value) for value in re.findall(r"wns max\s+(-?\d+\.\d+)", log)]


def insertion_lines(combo: list[dict[str, Any]], buffer_cell: str) -> tuple[str, list[str]]:
    names: list[str] = []
    lines: list[str] = []
    for index, template in enumerate(combo, start=1):
        name, net = f"oracle_l1_buf_{index}", f"oracle_l1_net_{index}"
        names.append(name)
        x, y = template["location"]
        lines.append(f"insert_buffer -buffer_cell {buffer_cell} -load_pins [get_pins {{{template['load_pin']}}}] -location {{{x} {y}}} -buffer_name {name} -net_name {net}")
        lines.append("detailed_placement -max_displacement 5")
        lines.append("if {[catch {check_placement} placement_error]} { puts \"ORACLE|PLACEMENT|0\"; exit 2 }")
    return "\n".join(lines), names


def seed_tcl(combo: list[dict[str, Any]], buffer_cell: str, seed_container: str) -> tuple[str, list[str]]:
    inserts, names = insertion_lines(combo, buffer_cell)
    tcl = f'''set ::env(LIB_FILES) [glob /OpenROAD-flow-scripts/flow/platforms/asap7/lib/NLDM/asap7sc7p5t*RVT*FF*nldm*lib*]
set ::env(REPORTS_DIR) /workspace/agent/oracle_workspace/private_l1_buffer_seed
set ::env(SKIP_REPORT_METRICS) 1
source /OpenROAD-flow-scripts/flow/scripts/util.tcl
source /OpenROAD-flow-scripts/flow/scripts/read_liberty.tcl
read_db /workspace/orfs/flow/results/asap7/jpeg/base/6_final.odb
read_sdc /workspace/orfs/flow/results/asap7/jpeg/base/6_final.sdc
source /OpenROAD-flow-scripts/flow/platforms/asap7/setRC.tcl
remove_fillers
estimate_parasitics -placement
puts "ORACLE|BASE"
report_wns
{inserts}
set inserted_target [get_cells -hierarchical -quiet *oracle_l1_buf_*]
if {{$inserted_target eq ""}} {{
  puts "ORACLE|INSERTED_TARGET|0"
  exit 3
}}
puts "ORACLE|INSERTED_TARGET|1"
puts "ORACLE|FINAL"
estimate_parasitics -placement
report_wns
puts "ORACLE|PATHS_BEGIN"
report_checks -path_delay max -path_group reg2reg -endpoint_path_count 5 -format json -fields {{capacitance slew fanout net input_pin}}
puts "ORACLE|PATHS_END"
puts "ORACLE|PLACEMENT|1"
write_db {seed_container}
exit
'''
    return tcl, names


def restore_tcl(seed_container: str, names: list[str], selected: list[str]) -> str:
    patterns = " ".join(f"*{name}*" for name in selected)
    expected_count = len(selected)
    return f'''set ::env(LIB_FILES) [glob /OpenROAD-flow-scripts/flow/platforms/asap7/lib/NLDM/asap7sc7p5t*RVT*FF*nldm*lib*]
set ::env(REPORTS_DIR) /workspace/agent/oracle_workspace/private_l1_buffer_seed
set ::env(SKIP_REPORT_METRICS) 1
source /OpenROAD-flow-scripts/flow/scripts/util.tcl
source /OpenROAD-flow-scripts/flow/scripts/read_liberty.tcl
read_db {seed_container}
read_sdc /workspace/orfs/flow/results/asap7/jpeg/base/6_final.sdc
source /OpenROAD-flow-scripts/flow/platforms/asap7/setRC.tcl
remove_fillers
estimate_parasitics -placement
puts "ORACLE|BASE"
report_wns
set remove_target [get_cells -hierarchical -quiet {{{patterns}}}]
if {{$remove_target eq ""}} {{
  puts "ORACLE|REMOVE_TARGET|0"
  exit 3
}}
puts "ORACLE|REMOVE_TARGET|1"
rsz::remove_buffers_cmd $remove_target
puts "ORACLE|REMOVE_DONE"
detailed_placement -max_displacement 5
if {{[catch {{check_placement}} placement_error]}} {{ puts "ORACLE|PLACEMENT|0"; exit 2 }}
puts "ORACLE|RESTORE"
estimate_parasitics -placement
report_wns
puts "ORACLE|PLACEMENT|1"
exit
'''


def main() -> None:
    parser = argparse.ArgumentParser(description="PRIVATE persistent L1 buffer fault-seed search.")
    parser.add_argument("--max-templates", type=int, default=10)
    parser.add_argument("--min-faults", type=int, default=2)
    parser.add_argument("--max-faults", type=int, default=4)
    parser.add_argument("--max-combinations", type=int, default=24)
    parser.add_argument("--buffer-cell", default="BUFx2_ASAP7_75t_R")
    args = parser.parse_args()
    work = PRIVATE_ROOT / datetime.now().strftime("search-%Y%m%d-%H%M%S")
    work.mkdir(parents=True, exist_ok=False)
    try:
        if not BASE_ODB.is_file() or not BASE_DEF.is_file():
            raise FileNotFoundError("JPEG/ASAP7 reference ODB or DEF not found")
        candidates = templates(DEFAULT_SEED, args.max_templates)
        scenarios = 0
        verified = None
        for count in range(args.min_faults, args.max_faults + 1):
            for combo in itertools.combinations(candidates, count):
                if scenarios >= args.max_combinations or verified is not None:
                    break
                scenarios += 1
                temporary = work / f"candidate-{scenarios:03d}.odb"
                seed_text, names = seed_tcl(list(combo), args.buffer_cell, f"/workspace/agent/{temporary.relative_to(ROOT)}")
                log = run_tcl(work, f"candidate-{scenarios:03d}", seed_text)
                qos = values(log)
                legal = "ORACLE|PLACEMENT|1" in log and temporary.is_file()
                action_visible = "ORACLE|INSERTED_TARGET|1" in log
                if not legal or not action_visible or len(qos) < 2 or qos[-1] >= 0.0:
                    temporary.unlink(missing_ok=True)
                    continue
                all_log = run_tcl(work, f"candidate-{scenarios:03d}-restore-all", restore_tcl(f"/workspace/agent/{temporary.relative_to(ROOT)}", names, names))
                all_qos = values(all_log)
                all_removed = re.findall(r"\[INFO RSZ-0026\] Removed (\d+) buffers\.", all_log)
                all_removed_count = int(all_removed[-1]) if all_removed else None
                all_restores = (
                    "ORACLE|REMOVE_TARGET|1" in all_log
                    and "ORACLE|REMOVE_DONE" in all_log
                    and all_removed_count == len(names)
                    and "ORACLE|PLACEMENT|1" in all_log
                    and len(all_qos) >= 2
                    and all_qos[-1] >= 0.0
                )
                leave_one_unrepaired_negative = True
                for index, name in enumerate(names, start=1):
                    restore_subset = [other for other in names if other != name]
                    one_log = run_tcl(work, f"candidate-{scenarios:03d}-leave-one-{index}", restore_tcl(f"/workspace/agent/{temporary.relative_to(ROOT)}", names, restore_subset))
                    one_qos = values(one_log)
                    one_removed = re.findall(r"\[INFO RSZ-0026\] Removed (\d+) buffers\.", one_log)
                    one_removed_count = int(one_removed[-1]) if one_removed else None
                    leave_one_unrepaired_negative = leave_one_unrepaired_negative and (
                        "ORACLE|REMOVE_TARGET|1" in one_log
                        and "ORACLE|REMOVE_DONE" in one_log
                        and one_removed_count == len(restore_subset)
                        and "ORACLE|PLACEMENT|1" in one_log
                        and len(one_qos) >= 2
                        and one_qos[-1] < 0.0
                    )
                if all_restores and leave_one_unrepaired_negative:
                    SEED_DIR.mkdir(parents=True, exist_ok=True)
                    final_seed = SEED_DIR / "fault_seed.odb"
                    temporary.replace(final_seed)
                    verified = {"fault_count": count, "seed_sha256": sha256(final_seed)}
                else:
                    temporary.unlink(missing_ok=True)
            if scenarios >= args.max_combinations or verified is not None:
                break
        result = {
            "status": "ok",
            "operation": "private_oracle_l1_persistent_buffer_seed_search",
            "agent_visibility": "hidden",
            "reference_odb_sha256": sha256(BASE_ODB),
            "templates_discovered": len(candidates),
            "scenarios_evaluated": scenarios,
            "oracle_verified_l1_case": verified is not None,
            "verified_case": verified,
            "disclosure": "No target instance, net, load pin, placement, inserted buffer identity, action order or raw oracle log is emitted.",
        }
        (work / "sanitized_summary.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(json.dumps(result, indent=2, ensure_ascii=False))
    except Exception as error:
        print(json.dumps({"status": "error", "operation": "private_oracle_l1_persistent_buffer_seed_search", "error": str(error)}, indent=2, ensure_ascii=False))
        raise SystemExit(2)


if __name__ == "__main__":
    main()
