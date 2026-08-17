#!/usr/bin/env python3
"""Read-only candidate catalog for an instance in the current episode ODB.

Unlike the earlier smoke script, this program never reads 6_final.def to infer a
master.  The master and legal library candidates come from the supplied current
work ODB, so catalog output remains valid after a committed ECO action.
"""

import argparse
import hashlib
import json
import re
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
RUNS_DIR = ROOT / "runs"
ORFS_ROOT = Path("/mnt/d/OpenROAD/OpenROAD-flow-scripts")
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


def parse_equivalent_cells(block: str) -> list[dict[str, Any]]:
    cells: list[dict[str, Any]] = []
    pattern = re.compile(
        r"^\s*([A-Za-z0-9_]+)\s+"
        r"([0-9.eE+-]+)\s+([0-9.eE+-]+)\s+"
        r"([0-9.eE+-]+)\s+([0-9.eE+-]+)\s+([A-Za-z0-9_+-]+)\s*$",
        re.MULTILINE,
    )
    for match in pattern.finditer(block):
        cell, area, area_ratio, leakage, leakage_ratio, vt = match.groups()
        cells.append(
            {
                "master": cell,
                "area_um2": float(area),
                "area_ratio": float(area_ratio),
                "leakage_w": float(leakage),
                "leakage_ratio": float(leakage_ratio),
                "vt_type": vt,
            }
        )
    return cells


def parse_filtered_buffers(block: str) -> list[dict[str, Any]]:
    buffers: list[dict[str, Any]] = []
    marker = "Filtered Buffer Report:"
    if marker not in block:
        return buffers
    block = block.split(marker, 1)[1]
    pattern = re.compile(
        r"^\s*([A-Za-z0-9_]+)\s+"
        r"([0-9.eE+-]+)\s+([0-9.eE+-]+)\s+([0-9.eE+-]+)\s+"
        r"(\d+)\s+(\S+)\s+([A-Za-z0-9_+-]+)\s*$",
        re.MULTILINE,
    )
    for match in pattern.finditer(block):
        cell, drive_res, drive_cin, leakage, site_height, footprint, vt = match.groups()
        buffers.append(
            {
                "master": cell,
                "drive_resistance": float(drive_res),
                "drive_resistance_times_cin": float(drive_cin),
                "leakage_w": float(leakage),
                "site_height": int(site_height),
                "footprint": footprint,
                "vt_type": vt,
            }
        )
    return buffers


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Return equivalent resize cells and filtered buffers for an instance in a supplied current ODB."
    )
    parser.add_argument("--instance", required=True, help="Target instance in the supplied ODB")
    parser.add_argument("--state", required=True, help="Current episode ODB, relative to project root or absolute")
    args = parser.parse_args()

    if not INSTANCE_RE.fullmatch(args.instance):
        raise SystemExit("error: --instance contains unsupported characters")
    supplied_state = Path(args.state)
    state_path = supplied_state if supplied_state.is_absolute() else ROOT / supplied_state
    state_path = state_path.resolve()
    if not state_path.is_file():
        raise SystemExit(f"error: state ODB not found: {state_path}")
    state_relative = project_relative(state_path)

    run_id = datetime.now().strftime("candidate-catalog-%Y%m%d-%H%M%S")
    run_dir = RUNS_DIR / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    tcl_path = run_dir / "inspect_candidates.tcl"
    raw_log_path = run_dir / "raw_openroad.log"
    result_path = run_dir / "candidate_catalog.json"

    state_in_container = f"/workspace/agent/{state_relative}"
    tcl_path.write_text(
        f'''set ::env(LIB_FILES) [glob /OpenROAD-flow-scripts/flow/platforms/asap7/lib/NLDM/asap7sc7p5t*RVT*FF*nldm*lib*]
set ::env(REPORTS_DIR) /workspace/agent/runs/{run_id}
set ::env(SKIP_REPORT_METRICS) 1
source /OpenROAD-flow-scripts/flow/scripts/util.tcl
source /OpenROAD-flow-scripts/flow/scripts/read_liberty.tcl
read_db {state_in_container}
set target [get_cells {args.instance}]
if {{[llength $target] != 1}} {{
  puts "AGENT_ERROR|target instance not found or ambiguous: {args.instance}"
  exit 2
}}
set target_lib_cell [get_lib_cells -of_objects $target]
puts "AGENT_META|instance|[get_full_name $target]"
puts "AGENT_META|master_full|[get_full_name $target_lib_cell]"
puts "AGENT_EQUIV_BEGIN"
report_equiv_cells -all $target_lib_cell
puts "AGENT_EQUIV_END"
puts "AGENT_FILTERED_BUFFERS_BEGIN"
report_buffers -filtered
puts "AGENT_FILTERED_BUFFERS_END"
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
        f"source /OpenROAD-flow-scripts/env.sh && openroad -exit /workspace/agent/runs/{run_id}/inspect_candidates.tcl",
    ]
    completed = subprocess.run(command, text=True, capture_output=True)
    report = completed.stdout + completed.stderr
    raw_log_path.write_text(report, encoding="utf-8")

    metadata: dict[str, str] = {}
    for line in report.splitlines():
        if line.startswith("AGENT_META|"):
            _, key, value = line.split("|", 2)
            metadata[key] = value
    equivalent_cells = parse_equivalent_cells(extract_between(report, "AGENT_EQUIV_BEGIN", "AGENT_EQUIV_END"))
    filtered_buffers = parse_filtered_buffers(
        extract_between(report, "AGENT_FILTERED_BUFFERS_BEGIN", "AGENT_FILTERED_BUFFERS_END")
    )
    current_master = metadata.get("master_full", "").rsplit("/", 1)[-1]
    resize_candidates = [
        {"type": "resize_cell", "instance": args.instance, "target_master": cell["master"]}
        for cell in equivalent_cells
        if cell["master"] != current_master
    ]
    filtered_buffer_masters = {buffer["master"] for buffer in filtered_buffers}
    remove_candidates = (
        [{"type": "remove_buffer", "instance": args.instance}]
        if current_master in filtered_buffer_masters
        else []
    )

    result = {
        "run_id": run_id,
        "status": "ok" if completed.returncode == 0 else "error",
        "read_only_contract": {
            "state_odb_modified": False,
            "reference_odb_modified": False,
            "automatic_repair_invoked": False,
        },
        "state": {"path": state_relative, "sha256": sha256(state_path)},
        "instance": {
            "name": metadata.get("instance", args.instance),
            "master_full": metadata.get("master_full"),
            "master": current_master or None,
        },
        "equivalent_cells": equivalent_cells,
        "filtered_buffers": filtered_buffers,
        "legal_action_templates": {
            "resize_cell": resize_candidates,
            "insert_buffer": [],
            "remove_buffer": remove_candidates,
        },
        "buffer_library_options": [buffer["master"] for buffer in filtered_buffers],
        "notes": [
            "Equivalent resize candidates are derived from the master in the supplied current ODB, not a reference DEF.",
            "Buffer masters are library options only; insert_buffer is withheld until a separate current-state placement-policy catalog provides an exact branch, load pins and location.",
            "remove_buffer is offered only when the current inspected instance is a visible filtered library buffer; it remains subject to preview, legality and QoR gates.",
            "No-op resize to the current master is excluded from legal_action_templates.resize_cell.",
        ],
        "raw_log": str(raw_log_path.relative_to(ROOT)),
    }
    result_path.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))
    if completed.returncode != 0:
        raise SystemExit(completed.returncode)


if __name__ == "__main__":
    main()
