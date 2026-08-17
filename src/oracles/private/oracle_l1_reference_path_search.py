#!/usr/bin/env python3
"""PRIVATE L1 construction from clean-reference critical paths.

The constructor first reads JSON timing paths from the untouched 680 ps JPEG
reference.  It privately selects direct drive downgrades found on those actual
paths, then verifies reference -> weak -> reference in one legalised session.
No candidate identity or reference answer is emitted to stdout.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
ORFS = Path("/mnt/d/OpenROAD/OpenROAD-flow-scripts")
ODB = ORFS / "flow/results/asap7/jpeg/base/6_final.odb"
SDC = ORFS / "flow/results/asap7/jpeg/base/6_final.sdc"
SPEF = ORFS / "flow/results/asap7/jpeg/base/6_final.spef"
PRIVATE_ROOT = ROOT / "runs" / "oracle_workspace" / "private_l1_reference_path"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def run_tcl(private_dir: Path, name: str, tcl: str) -> tuple[int, str]:
    path = private_dir / f"{name}.tcl"
    path.write_text(tcl, encoding="utf-8")
    command = [
        "docker", "run", "--rm", "-u", f"{os.getuid()}:{os.getgid()}",
        "-v", f"{ORFS}:/workspace/orfs", "-v", f"{ROOT}:/workspace/agent",
        "-w", "/workspace/agent", "openroad/orfs", "bash", "-lc",
        f"source /OpenROAD-flow-scripts/env.sh && openroad -exit /workspace/agent/{path.relative_to(ROOT)}",
    ]
    completed = subprocess.run(command, cwd=ROOT, text=True, capture_output=True)
    log = completed.stdout + completed.stderr
    (private_dir / f"{name}.log").write_text(log, encoding="utf-8")
    return completed.returncode, log


def between(text: str, begin: str, end: str) -> str:
    found = re.search(re.escape(begin) + r"\s*(.*?)\s*" + re.escape(end), text, re.DOTALL)
    return found.group(1) if found else ""


def weaker(master: str) -> str | None:
    match = re.search(r"x([2-9]|[1-9][0-9]+)(?=_ASAP7_75t_R$)", master)
    if not match:
        return None
    return master[: match.start()] + "x1" + master[match.end() :]


def metric(log: str, label: str) -> float | None:
    section = between(log, f"ORACLE|{label}", "ORACLE|NEXT")
    if not section:
        # Last report has no following generic boundary; use a lookahead fallback.
        match = re.search(rf"ORACLE\|{re.escape(label)}\s*\n(.*?)(?=ORACLE\||\Z)", log, flags=re.DOTALL)
        section = match.group(1) if match else ""
    found = re.search(r"\bwns\s+(?:max\s+)?(-?\d+(?:\.\d+)?)", section, flags=re.IGNORECASE)
    return float(found.group(1)) if found else None


def reference_paths_tcl() -> str:
    return '''set ::env(LIB_FILES) [glob /OpenROAD-flow-scripts/flow/platforms/asap7/lib/NLDM/asap7sc7p5t*RVT*FF*nldm*lib*]
set ::env(REPORTS_DIR) /workspace/agent/runs/oracle_workspace/private_l1_reference_path
set ::env(SKIP_REPORT_METRICS) 1
source /OpenROAD-flow-scripts/flow/scripts/util.tcl
source /OpenROAD-flow-scripts/flow/scripts/read_liberty.tcl
read_db /workspace/orfs/flow/results/asap7/jpeg/base/6_final.odb
read_sdc /workspace/orfs/flow/results/asap7/jpeg/base/6_final.sdc
read_spef /workspace/orfs/flow/results/asap7/jpeg/base/6_final.spef
source /OpenROAD-flow-scripts/flow/platforms/asap7/setRC.tcl
puts "ORACLE|REFERENCE_PATHS_BEGIN"
report_checks -path_delay max -path_group reg2reg -group_path_count 16 -endpoint_path_count 2 -format json -fields {capacitance slew fanout net input_pin}
puts "ORACLE|REFERENCE_PATHS_END"
exit
'''


def discover(private_dir: Path) -> list[dict[str, str]]:
    returncode, log = run_tcl(private_dir, "reference-paths", reference_paths_tcl())
    if returncode != 0:
        return []
    try:
        paths = json.loads(between(log, "ORACLE|REFERENCE_PATHS_BEGIN", "ORACLE|REFERENCE_PATHS_END"))
    except json.JSONDecodeError:
        return []
    seen: set[tuple[str, str, str]] = set()
    candidates: list[dict[str, str]] = []
    for check_index, check in enumerate(paths.get("checks", []), start=1):
        endpoint_group = str(
            check.get("endpoint")
            or check.get("end_point")
            or check.get("endpoint_pin")
            or f"unlabeled-check-{check_index}"
        )
        try:
            # OpenROAD JSON expresses timing values in seconds; only ordering is
            # used privately here, so no unit conversion is needed for selection.
            path_slack = float(check.get("slack"))
        except (TypeError, ValueError):
            path_slack = float("inf")
        for point in check.get("source_path", []):
            instance = str(point.get("instance") or "")
            master = str(point.get("cell") or "")
            net = str(point.get("net") or "")
            weak = weaker(master)
            if not instance or not weak:
                continue
            # Exclude clock-tree objects; L1 must be a data-path ECO.
            if "clk" in instance.lower() or "clk" in net.lower():
                continue
            key = (instance, master, weak)
            if key in seen:
                continue
            seen.add(key)
            candidates.append({
                "instance": instance,
                "reference_master": master,
                "weak_master": weak,
                "endpoint_group": endpoint_group,
                "reference_path_slack": path_slack,
            })
    return candidates


def roundtrip_tcl(candidate: dict[str, str]) -> str:
    return f'''set ::env(LIB_FILES) [glob /OpenROAD-flow-scripts/flow/platforms/asap7/lib/NLDM/asap7sc7p5t*RVT*FF*nldm*lib*]
set ::env(REPORTS_DIR) /workspace/agent/runs/oracle_workspace/private_l1_reference_path
set ::env(SKIP_REPORT_METRICS) 1
source /OpenROAD-flow-scripts/flow/scripts/util.tcl
source /OpenROAD-flow-scripts/flow/scripts/read_liberty.tcl
read_db /workspace/orfs/flow/results/asap7/jpeg/base/6_final.odb
read_sdc /workspace/orfs/flow/results/asap7/jpeg/base/6_final.sdc
read_spef /workspace/orfs/flow/results/asap7/jpeg/base/6_final.spef
source /OpenROAD-flow-scripts/flow/platforms/asap7/setRC.tcl
puts "ORACLE|REFERENCE_WNS"
report_wns
puts "ORACLE|NEXT"
remove_fillers
if {{[catch {{replace_cell {candidate['instance']} {candidate['weak_master']}}} weak_error]}} {{ puts "ORACLE|WEAK_REPLACE|0"; exit 2 }}
detailed_placement -max_displacement 5
if {{[catch {{check_placement}} weak_place_error]}} {{ puts "ORACLE|WEAK_PLACEMENT|0"; exit 2 }}
puts "ORACLE|WEAK_PLACEMENT|1"
puts "ORACLE|WEAK_WNS"
report_wns
puts "ORACLE|NEXT"
if {{[catch {{replace_cell {candidate['instance']} {candidate['reference_master']}}} restore_error]}} {{ puts "ORACLE|RESTORE_REPLACE|0"; exit 2 }}
detailed_placement -max_displacement 5
if {{[catch {{check_placement}} restore_place_error]}} {{ puts "ORACLE|RESTORE_PLACEMENT|0"; exit 2 }}
puts "ORACLE|RESTORE_PLACEMENT|1"
puts "ORACLE|RESTORE_WNS"
report_wns
puts "ORACLE|NEXT"
exit
'''


def evaluate(private_dir: Path, candidate: dict[str, str], index: int) -> dict[str, Any]:
    code, log = run_tcl(private_dir, f"roundtrip-{index:02d}", roundtrip_tcl(candidate))
    record = {
        **candidate,
        "returncode": code,
        "reference_wns_ps": metric(log, "REFERENCE_WNS"),
        "weak_wns_ps": metric(log, "WEAK_WNS"),
        "restore_wns_ps": metric(log, "RESTORE_WNS"),
        "weak_legal": "ORACLE|WEAK_PLACEMENT|1" in log,
        "restore_legal": "ORACLE|RESTORE_PLACEMENT|1" in log,
    }
    return record


def qualifies(record: dict[str, Any]) -> bool:
    values = [record["reference_wns_ps"], record["weak_wns_ps"], record["restore_wns_ps"]]
    return (
        record["returncode"] == 0 and record["weak_legal"] and record["restore_legal"]
        and all(value is not None for value in values)
        and record["reference_wns_ps"] >= 0 and record["weak_wns_ps"] < 0 and record["restore_wns_ps"] >= 0
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="PRIVATE L1 reference-path reversible search.")
    parser.add_argument("--max-candidates", type=int, default=16)
    parser.add_argument("--catalog-only", action="store_true")
    args = parser.parse_args()
    if not all(path.is_file() for path in (ODB, SDC, SPEF)):
        raise SystemExit("error: immutable JPEG/ASAP7 reference collateral not found")
    private_dir = PRIVATE_ROOT / datetime.now().strftime("l1-%Y%m%d-%H%M%S")
    private_dir.mkdir(parents=True, exist_ok=False)
    candidates = discover(private_dir)
    endpoint_groups = {candidate["endpoint_group"] for candidate in candidates}
    grouped_counts: dict[str, int] = {}
    for candidate in candidates:
        grouped_counts[candidate["endpoint_group"]] = grouped_counts.get(candidate["endpoint_group"], 0) + 1
    preflight = {
        "reference_path_candidates_discovered": len(candidates),
        "direct_weak_equivalent_candidates": len(candidates),
        "distinct_endpoint_groups": len(endpoint_groups),
        "endpoint_group_candidates_min": min(grouped_counts.values()) if grouped_counts else 0,
        "endpoint_group_candidates_max": max(grouped_counts.values()) if grouped_counts else 0,
        "disclosure": "Counts only; reference path identities and candidate masters remain private.",
    }
    if args.catalog_only:
        result = {
            "status": "ok", "operation": "private_oracle_l1_reference_path_catalog", "agent_visibility": "hidden",
            "reference_odb_sha256": sha256(ODB), "candidate_preflight": preflight, "sta_roundtrips_run": 0,
            "disclosure": "No candidate identity, master or raw oracle artifact is emitted.",
        }
        (private_dir / "sanitized_summary.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return
    records = [evaluate(private_dir, candidate, index) for index, candidate in enumerate(candidates[: args.max_candidates], start=1)]
    winners = [record for record in records if qualifies(record)]
    if winners:
        (private_dir / "winner_private.json").write_text(json.dumps(winners[0], indent=2), encoding="utf-8")
    result = {
        "status": "ok", "operation": "private_oracle_l1_reference_path_roundtrip", "agent_visibility": "hidden",
        "reference_odb_sha256": sha256(ODB), "candidate_preflight": preflight,
        "sta_roundtrips_run": len(records),
        "weak_physical_legal": sum(1 for record in records if record["weak_legal"]),
        "negative_after_weakening": sum(1 for record in records if (record["weak_wns_ps"] or 0) < 0),
        "oracle_verified_l1_case": bool(winners),
        "summary": (
            "A private reference-path reversible one-step L1 case exists and is ready for isolated case materialization."
            if winners else
            "No reversible one-step L1 closure was found in the tested clean-reference path candidates."
        ),
        "disclosure": "No instance, reference/weak master, private winner or raw oracle artifact is emitted.",
    }
    (private_dir / "sanitized_summary.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
