#!/usr/bin/env python3
"""Read-only system-level timing cluster diagnosis.

The tool intentionally does not inspect hidden perturbation contents.  It uses
only the current ODB, constraints, SPEF, and visible report_checks JSON to find
shared failing endpoint/cone structures.  Its output is a hypothesis summary,
not a claim about the true hidden IR/PVT cause.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

from runtime.case_runtime import case_id, load_case, timing_setup_tcl

ROOT = Path(__file__).resolve().parents[2]
ORFS_ROOT = Path("/mnt/d/OpenROAD/OpenROAD-flow-scripts")
RUNS_DIR = ROOT / "runs"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def relative(path: Path) -> str:
    return str(path.resolve().relative_to(ROOT.resolve()))


def between(text: str, left: str, right: str) -> str:
    match = re.search(re.escape(left) + r"\s*(.*?)\s*" + re.escape(right), text, re.DOTALL)
    return match.group(1) if match else ""


def ps(value: Any) -> float | None:
    try:
        return round(float(value) * 1e12, 3)
    except (TypeError, ValueError):
        return None


def path_cells(check: dict[str, Any]) -> list[dict[str, Any]]:
    """Return visible positive same-instance arc records in timing order."""
    cells: list[dict[str, Any]] = []
    for left, right in zip(check.get("source_path", []), check.get("source_path", [])[1:]):
        instance = left.get("instance")
        if not instance or instance != right.get("instance"):
            continue
        arrive_l, arrive_r = ps(left.get("arrival")), ps(right.get("arrival"))
        if arrive_l is None or arrive_r is None:
            continue
        delay = round(arrive_r - arrive_l, 3)
        if delay <= 0:
            continue
        cells.append(
            {
                "instance": instance,
                "cell": right.get("cell") or left.get("cell"),
                "input_pin": left.get("pin"),
                "output_pin": right.get("pin"),
                "input_net": left.get("net"),
                "output_net": right.get("net"),
                "cell_arc_delay_ps": delay,
            }
        )
    return cells


def signature(check: dict[str, Any], cells: list[dict[str, Any]]) -> tuple[str, str, tuple[str, ...]]:
    return (str(check.get("startpoint")), str(check.get("endpoint")), tuple(str(item["instance"]) for item in cells))


def analyze(paths: dict[str, Any]) -> dict[str, Any]:
    unique: list[dict[str, Any]] = []
    seen: set[tuple[str, str, tuple[str, ...]]] = set()
    for raw in paths.get("checks", []):
        cells = path_cells(raw)
        key = signature(raw, cells)
        if not cells or key in seen:
            continue
        seen.add(key)
        unique.append(
            {
                "startpoint": raw.get("startpoint"),
                "endpoint": raw.get("endpoint"),
                "slack_ps": ps(raw.get("slack")),
                "cells": cells,
            }
        )
    endpoint_map: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in unique:
        endpoint_map[str(item["endpoint"])].append(item)
    clusters: list[dict[str, Any]] = []
    for endpoint, endpoint_paths in endpoint_map.items():
        by_instance: dict[str, dict[str, Any]] = {}
        total_negative_slack = sum(abs(item["slack_ps"] or 0.0) for item in endpoint_paths)
        for path_index, path in enumerate(endpoint_paths):
            for position, cell in enumerate(path["cells"]):
                record = by_instance.setdefault(
                    cell["instance"],
                    {
                        "instance": cell["instance"],
                        "cell": cell["cell"],
                        "max_cell_arc_delay_ps": cell["cell_arc_delay_ps"],
                        "path_coverage": set(),
                        "positions": [],
                        "input_net": cell["input_net"],
                        "output_net": cell["output_net"],
                    },
                )
                record["max_cell_arc_delay_ps"] = max(record["max_cell_arc_delay_ps"], cell["cell_arc_delay_ps"])
                record["path_coverage"].add(path_index)
                record["positions"].append(position)
        members = []
        for record in by_instance.values():
            coverage = len(record.pop("path_coverage"))
            positions = record.pop("positions")
            record["path_coverage"] = coverage
            record["mean_path_position"] = round(sum(positions) / len(positions), 1)
            # Priority balances a cell's visible delay and the number of unique
            # failing paths to the same endpoint that contain it.
            record["cluster_priority"] = round(record["max_cell_arc_delay_ps"] * coverage, 3)
            members.append(record)
        members.sort(key=lambda item: item["cluster_priority"], reverse=True)
        clusters.append(
            {
                "cluster_id": f"endpoint:{endpoint}",
                "endpoint": endpoint,
                "unique_path_count": len(endpoint_paths),
                "aggregate_negative_slack_ps": round(total_negative_slack, 3),
                "members": members[:16],
                "hypothesis": "Several visible cell arcs in paths ending at this endpoint may jointly contribute to the violation. This is a testable cone hypothesis, not an identification of the hidden perturbation.",
            }
        )
    clusters.sort(key=lambda item: (item["aggregate_negative_slack_ps"], item["unique_path_count"]), reverse=True)

    segments: list[dict[str, Any]] = []
    for path in unique:
        prominent = [cell for cell in path["cells"] if cell["cell_arc_delay_ps"] >= 24.0]
        # Consecutive prominent arcs along a single visible data path form a
        # topology segment that may warrant sequential, state-bound exploration.
        run: list[dict[str, Any]] = []
        for cell in prominent:
            if not run or cell["instance"] != run[-1]["instance"]:
                run.append(cell)
        if len(run) >= 3:
            segments.append(
                {
                    "startpoint": path["startpoint"],
                    "endpoint": path["endpoint"],
                    "slack_ps": path["slack_ps"],
                    "members": [{"instance": cell["instance"], "cell": cell["cell"], "cell_arc_delay_ps": cell["cell_arc_delay_ps"]} for cell in run[:12]],
                    "segment_delay_sum_ps": round(sum(cell["cell_arc_delay_ps"] for cell in run), 3),
                    "hypothesis": "A contiguous visible high-cell-delay segment exists; assess sequential atomic changes only through state-bound previews, never by assuming a multi-cell action will improve timing.",
                }
            )
    segments.sort(key=lambda item: item["segment_delay_sum_ps"], reverse=True)
    return {
        "unique_failing_paths": len(unique),
        "shared_endpoint_clusters": clusters[:5],
        "dominant_topological_segments": segments[:5],
        "system_boundary": "The cluster is derived only from visible timing paths. It does not reveal or infer the hidden derate instance list/factor, and it does not prove any member is a physical root cause.",
    }


def lifecycle(raw: str) -> dict[str, bool]:
    stages = ["LIBRARIES", "DB", "SDC", "SPEF", "RC", "PERTURB", "SEED_STATE", "CLUSTER_BEGIN", "CLUSTER_END"]
    return {stage.lower(): f"AGENT_STAGE|{stage}" in raw for stage in stages}


def main() -> None:
    parser = argparse.ArgumentParser(description="Diagnose shared system-level timing clusters in a current episode ODB.")
    parser.add_argument("--state", required=True)
    args = parser.parse_args()
    case = load_case()
    state = Path(args.state)
    state = state if state.is_absolute() else ROOT / state
    state = state.resolve()
    if not state.is_file():
        raise SystemExit(f"error: state ODB not found: {state}")
    run_id = datetime.now().strftime("inspect-cluster-%Y%m%d-%H%M%S")
    run_dir = RUNS_DIR / run_id
    run_dir.mkdir(parents=True, exist_ok=False)
    tcl = run_dir / "inspect_cluster.tcl"
    tcl.write_text(
        f'''set ::env(LIB_FILES) [glob /OpenROAD-flow-scripts/flow/platforms/asap7/lib/NLDM/asap7sc7p5t*RVT*FF*nldm*lib*]
set ::env(REPORTS_DIR) /workspace/agent/runs/{run_id}
set ::env(SKIP_REPORT_METRICS) 1
source /OpenROAD-flow-scripts/flow/scripts/util.tcl
source /OpenROAD-flow-scripts/flow/scripts/read_liberty.tcl
puts "AGENT_STAGE|LIBRARIES"
read_db /workspace/agent/{relative(state)}
puts "AGENT_STAGE|DB"
{timing_setup_tcl(case, stage_markers=True)}
puts "AGENT_STAGE|CLUSTER_BEGIN"
puts "AGENT_CLUSTER_PATHS_BEGIN"
report_checks -path_delay max -path_group reg2reg -group_path_count 12 -endpoint_path_count 3 -format json -fields {{capacitance slew fanout net input_pin}}
puts "AGENT_CLUSTER_PATHS_END"
puts "AGENT_STAGE|CLUSTER_END"
exit
''',
        encoding="utf-8",
    )
    uid = subprocess.check_output(["id", "-u"], text=True).strip()
    gid = subprocess.check_output(["id", "-g"], text=True).strip()
    command = ["docker", "run", "--rm", "-u", f"{uid}:{gid}", "-v", f"{ORFS_ROOT}:/workspace/orfs", "-v", f"{ROOT}:/workspace/agent", "-w", "/workspace/agent", "openroad/orfs", "bash", "-lc", f"source /OpenROAD-flow-scripts/env.sh && openroad -exit /workspace/agent/runs/{run_id}/inspect_cluster.tcl"]
    done = subprocess.run(command, text=True, capture_output=True)
    raw = done.stdout + done.stderr
    raw_path = run_dir / "raw_openroad.log"
    raw_path.write_text(raw, encoding="utf-8")
    encoded = between(raw, "AGENT_CLUSTER_PATHS_BEGIN", "AGENT_CLUSTER_PATHS_END")
    try:
        paths = json.loads(encoded)
        system = analyze(paths)
        error = None
    except json.JSONDecodeError as exc:
        system, error = {}, f"path JSON parse failed: {exc.msg}"
    result = {
        "case_id": case_id(case),
        "run_id": run_id,
        "status": "ok" if done.returncode == 0 and error is None else "error",
        "state": {"path": relative(state), "sha256": sha256(state)},
        "read_only_contract": {"state_odb_modified": False, "reference_odb_modified": False, "automatic_repair_invoked": False, "hidden_derate_exposed_to_agent": False},
        "system_cluster": system,
        "parse_error": error,
        "diagnostic": {"returncode": done.returncode, "stages_reached": lifecycle(raw)},
        "raw_log": str(raw_path.relative_to(ROOT)),
    }
    (run_dir / "cluster.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))
    if done.returncode != 0:
        raise SystemExit(done.returncode)


if __name__ == "__main__":
    main()
