#!/usr/bin/env python3
"""PRIVATE reversible one-step L1 benchmark constructor.

The L1 answer is intentionally guaranteed by construction: the oracle weakens
one reference cell, then attempts the reverse replacement back to its original
reference master in the same legalised OpenROAD session.  Stdout is aggregate
only; private identity and winner details remain under oracle_workspace.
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
REFERENCE_ODB = ORFS / "flow/results/asap7/jpeg/base/6_final.odb"
REFERENCE_DEF = ORFS / "flow/results/asap7/jpeg/base/6_final.def"
PRIVATE_ROOT = ROOT / "runs" / "oracle_workspace" / "private_l1_reversible"

# Private seed derives from the visible critical cluster during development.
# It must never be shown to the agent as a reference answer list.
SEED_INSTANCES = (
    "u29720", "u29722", "u29729", "u29730", "u29731", "u29732",
    "u29733", "u29736", "u29737", "u29738", "u29739", "u29740",
    "place17800",
)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def def_masters() -> dict[str, str]:
    text = REFERENCE_DEF.read_text(encoding="utf-8", errors="ignore")
    return dict(re.findall(r"^\s*-\s+(\S+)\s+(\S+)", text, flags=re.MULTILINE))


def weaker_master(master: str) -> str | None:
    """Generate only a direct same-function drive downgrade, e.g. x2 -> x1."""
    match = re.search(r"x([2-9])(?=_ASAP7_75t_R$)", master)
    if not match:
        return None
    return master[: match.start()] + "x1" + master[match.end() :]


def metric(log: str, label: str) -> float | None:
    section = re.search(
        rf"ORACLE\|{re.escape(label)}\s*\n(.*?)(?=ORACLE\||\Z)",
        log,
        flags=re.DOTALL,
    )
    if not section:
        return None
    found = re.search(r"\bwns\s+(?:max\s+)?(-?\d+(?:\.\d+)?)", section.group(1), flags=re.IGNORECASE)
    return float(found.group(1)) if found else None


def tcl_for(instance: str, reference_master: str, weak_master: str) -> str:
    return f'''set ::env(LIB_FILES) [glob /OpenROAD-flow-scripts/flow/platforms/asap7/lib/NLDM/asap7sc7p5t*RVT*FF*nldm*lib*]
set ::env(REPORTS_DIR) /workspace/agent/runs/oracle_workspace/private_l1_reversible
set ::env(SKIP_REPORT_METRICS) 1
source /OpenROAD-flow-scripts/flow/scripts/util.tcl
source /OpenROAD-flow-scripts/flow/scripts/read_liberty.tcl
read_db /workspace/orfs/flow/results/asap7/jpeg/base/6_final.odb
read_sdc /workspace/orfs/flow/results/asap7/jpeg/base/6_final.sdc
read_spef /workspace/orfs/flow/results/asap7/jpeg/base/6_final.spef
source /OpenROAD-flow-scripts/flow/platforms/asap7/setRC.tcl
puts "ORACLE|REFERENCE_WNS"
report_wns
remove_fillers
if {{[catch {{replace_cell {instance} {weak_master}}} weak_error]}} {{ puts "ORACLE|WEAK_REPLACE|0"; exit 2 }}
detailed_placement -max_displacement 5
if {{[catch {{check_placement}} weak_placement_error]}} {{ puts "ORACLE|WEAK_PLACEMENT|0"; exit 2 }}
puts "ORACLE|WEAK_PLACEMENT|1"
puts "ORACLE|WEAK_WNS"
report_wns
if {{[catch {{replace_cell {instance} {reference_master}}} restore_error]}} {{ puts "ORACLE|RESTORE_REPLACE|0"; exit 2 }}
detailed_placement -max_displacement 5
if {{[catch {{check_placement}} restore_placement_error]}} {{ puts "ORACLE|RESTORE_PLACEMENT|0"; exit 2 }}
puts "ORACLE|RESTORE_PLACEMENT|1"
puts "ORACLE|RESTORE_WNS"
report_wns
exit
'''


def evaluate(private_dir: Path, instance: str, reference_master: str, weak_master: str, number: int) -> dict[str, Any]:
    tcl_path = private_dir / f"candidate-{number:02d}.tcl"
    tcl_path.write_text(tcl_for(instance, reference_master, weak_master), encoding="utf-8")
    command = [
        "docker", "run", "--rm", "-u", f"{os.getuid()}:{os.getgid()}",
        "-v", f"{ORFS}:/workspace/orfs", "-v", f"{ROOT}:/workspace/agent",
        "-w", "/workspace/agent", "openroad/orfs", "bash", "-lc",
        f"source /OpenROAD-flow-scripts/env.sh && openroad -exit /workspace/agent/{tcl_path.relative_to(ROOT)}",
    ]
    done = subprocess.run(command, cwd=ROOT, text=True, capture_output=True)
    log = done.stdout + done.stderr
    (private_dir / f"candidate-{number:02d}.log").write_text(log, encoding="utf-8")
    return {
        "instance": instance,
        "reference_master": reference_master,
        "weak_master": weak_master,
        "returncode": done.returncode,
        "reference_wns_ps": metric(log, "REFERENCE_WNS"),
        "weak_wns_ps": metric(log, "WEAK_WNS"),
        "restore_wns_ps": metric(log, "RESTORE_WNS"),
        "weak_legal": "ORACLE|WEAK_PLACEMENT|1" in log,
        "restore_legal": "ORACLE|RESTORE_PLACEMENT|1" in log,
    }


def qualifies(record: dict[str, Any]) -> bool:
    values = (record["reference_wns_ps"], record["weak_wns_ps"], record["restore_wns_ps"])
    return (
        record["returncode"] == 0
        and record["weak_legal"]
        and record["restore_legal"]
        and all(value is not None for value in values)
        and record["reference_wns_ps"] >= 0
        and record["weak_wns_ps"] < 0
        and record["restore_wns_ps"] >= 0
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="PRIVATE reversible one-step L1 oracle search.")
    parser.add_argument("--max-candidates", type=int, default=len(SEED_INSTANCES))
    args = parser.parse_args()
    if not REFERENCE_DEF.is_file() or not REFERENCE_ODB.is_file():
        raise SystemExit("error: immutable JPEG/ASAP7 reference collateral not found")

    masters = def_masters()
    candidates = [
        (instance, masters[instance], weak)
        for instance in SEED_INSTANCES
        if instance in masters and (weak := weaker_master(masters[instance])) is not None
    ][: args.max_candidates]
    private_dir = PRIVATE_ROOT / datetime.now().strftime("l1-%Y%m%d-%H%M%S")
    private_dir.mkdir(parents=True, exist_ok=False)
    records = [evaluate(private_dir, *candidate, index) for index, candidate in enumerate(candidates, start=1)]
    winners = [record for record in records if qualifies(record)]
    if winners:
        (private_dir / "winner_private.json").write_text(json.dumps(winners[0], indent=2), encoding="utf-8")

    summary = {
        "status": "ok",
        "operation": "private_oracle_l1_reversible_roundtrip",
        "agent_visibility": "hidden",
        "reference_odb_sha256": sha256(REFERENCE_ODB),
        "weak_equivalent_candidates_generated": len(candidates),
        "evaluations_run": len(records),
        "weak_physical_legal": sum(1 for record in records if record["weak_legal"]),
        "restore_physical_legal": sum(1 for record in records if record["restore_legal"]),
        "negative_after_weakening": sum(1 for record in records if (record["weak_wns_ps"] or 0) < 0),
        "oracle_verified_l1_case": bool(winners),
        "summary": (
            "A private reversible one-step L1 case exists and can be materialized as an isolated benchmark."
            if winners else
            "No reversible one-step L1 closure was found in the declared direct weak-drive candidates."
        ),
        "disclosure": "No instance, reference/weak master, private winner or raw oracle artifact is emitted.",
    }
    (private_dir / "sanitized_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
