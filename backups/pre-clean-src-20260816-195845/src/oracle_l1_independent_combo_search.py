#!/usr/bin/env python3
"""PRIVATE L1 independent multi-fault reversible oracle.

This is deliberately not an associated-sequence construction.  It samples one
directly reversible drive downgrade from each distinct clean-reference endpoint
group, ranks those atomic weakenings by observed global WNS degradation, then
tests cumulative 2/3/4-fault sets.  A winner requires a negative weak state,
legal restoration to the reference masters, and a remaining violation whenever
any one restoration is omitted.  Stdout contains aggregate facts only.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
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
PRIVATE_ROOT = ROOT / "runs" / "oracle_workspace" / "private_l1_independent_combo"
DISCOVERY_MODULE = Path(__file__).with_name("oracle_l1_reference_path_search.py")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def discovery_module() -> Any:
    spec = importlib.util.spec_from_file_location("l1_reference_discovery", DISCOVERY_MODULE)
    if spec is None or spec.loader is None:
        raise RuntimeError("cannot import private reference-path discovery module")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def metric(log: str, label: str, kind: str) -> float | None:
    section = re.search(rf"ORACLE\|{re.escape(label)}\s*\n(.*?)(?=ORACLE\||\Z)", log, flags=re.DOTALL)
    if not section:
        return None
    patterns = (
        [r"\bwns\s+(?:max\s+)?(-?\d+(?:\.\d+)?)", r"worst\s+slack(?:\s+max)?\s+(-?\d+(?:\.\d+)?)"]
        if kind == "wns" else
        [r"\btns\s+(?:max\s+)?(-?\d+(?:\.\d+)?)", r"total\s+negative\s+slack\s+(-?\d+(?:\.\d+)?)"]
    )
    for pattern in patterns:
        found = re.search(pattern, section.group(1), flags=re.IGNORECASE)
        if found:
            return float(found.group(1))
    return None


def drive(master: str) -> int:
    found = re.search(r"x(\d+)(?=_ASAP7_75t_R$)", master)
    return int(found.group(1)) if found else 0


def representatives(candidates: list[dict[str, str]], limit: int) -> list[dict[str, str]]:
    """One strongest direct weak candidate per endpoint group; no shared instance."""
    grouped: dict[str, list[dict[str, str]]] = {}
    for candidate in candidates:
        grouped.setdefault(candidate["endpoint_group"], []).append(candidate)
    selected: list[dict[str, str]] = []
    used: set[str] = set()
    for group in sorted(grouped):
        choices = sorted(grouped[group], key=lambda item: (-drive(item["reference_master"]), item["instance"]))
        choice = next((item for item in choices if item["instance"] not in used), None)
        if choice:
            selected.append(choice)
            used.add(choice["instance"])
        if len(selected) >= limit:
            break
    return selected


def tcl_for(weak_actions: list[dict[str, str]], restore_actions: list[dict[str, str]], report_label: str) -> str:
    action_lines: list[str] = []
    for action in weak_actions:
        action_lines += [
            f"replace_cell {action['instance']} {action['weak_master']}",
            "detailed_placement -max_displacement 5",
            "if {[catch {check_placement} placement_error]} { puts \"ORACLE|PLACEMENT|0\"; exit 2 }",
        ]
    for action in restore_actions:
        action_lines += [
            f"replace_cell {action['instance']} {action['reference_master']}",
            "detailed_placement -max_displacement 5",
            "if {[catch {check_placement} placement_error]} { puts \"ORACLE|PLACEMENT|0\"; exit 2 }",
        ]
    block = "\n".join(action_lines)
    return f'''set ::env(LIB_FILES) [glob /OpenROAD-flow-scripts/flow/platforms/asap7/lib/NLDM/asap7sc7p5t*RVT*FF*nldm*lib*]
set ::env(REPORTS_DIR) /workspace/agent/runs/oracle_workspace/private_l1_independent_combo
set ::env(SKIP_REPORT_METRICS) 1
source /OpenROAD-flow-scripts/flow/scripts/util.tcl
source /OpenROAD-flow-scripts/flow/scripts/read_liberty.tcl
read_db /workspace/orfs/flow/results/asap7/jpeg/base/6_final.odb
read_sdc /workspace/orfs/flow/results/asap7/jpeg/base/6_final.sdc
read_spef /workspace/orfs/flow/results/asap7/jpeg/base/6_final.spef
source /OpenROAD-flow-scripts/flow/platforms/asap7/setRC.tcl
puts "ORACLE|BASE_WNS"
report_wns
puts "ORACLE|BASE_TNS"
report_tns
remove_fillers
{block}
puts "ORACLE|{report_label}_WNS"
report_wns
puts "ORACLE|{report_label}_TNS"
report_tns
exit
'''


def run(discovery: Any, private_dir: Path, tag: str, weak_actions: list[dict[str, str]], restore_actions: list[dict[str, str]], label: str) -> dict[str, Any]:
    code, log = discovery.run_tcl(private_dir, tag, tcl_for(weak_actions, restore_actions, label))
    return {
        "returncode": code,
        "legal": code == 0 and "ORACLE|PLACEMENT|0" not in log,
        "base_wns": metric(log, "BASE_WNS", "wns"),
        "base_tns": metric(log, "BASE_TNS", "tns"),
        "wns": metric(log, f"{label}_WNS", "wns"),
        "tns": metric(log, f"{label}_TNS", "tns"),
    }


def negative(result: dict[str, Any]) -> bool:
    return result["legal"] and result["wns"] is not None and result["tns"] is not None and (result["wns"] < 0 or result["tns"] < 0)


def main() -> None:
    parser = argparse.ArgumentParser(description="PRIVATE independent multi-fault L1 oracle search.")
    parser.add_argument("--max-groups", type=int, default=8)
    parser.add_argument("--max-faults", type=int, default=4, choices=(2, 3, 4))
    parser.add_argument("--catalog-only", action="store_true")
    args = parser.parse_args()
    if not ODB.is_file() or not DISCOVERY_MODULE.is_file():
        raise SystemExit("error: clean reference or private discovery module is missing")
    discovery = discovery_module()
    private_dir = PRIVATE_ROOT / datetime.now().strftime("l1-%Y%m%d-%H%M%S")
    private_dir.mkdir(parents=True, exist_ok=False)
    candidates = discovery.discover(private_dir)
    actions = representatives(candidates, args.max_groups)
    preflight = {
        "reference_path_candidates_discovered": len(candidates),
        "independent_endpoint_groups_sampled": len(actions),
        "max_faults_requested": args.max_faults,
        "disclosure": "Counts only; endpoint, instance, master and action identities remain private.",
    }
    if args.catalog_only:
        result = {
            "status": "ok", "operation": "private_oracle_l1_independent_combo_catalog",
            "agent_visibility": "hidden", "reference_odb_sha256": sha256(ODB),
            "candidate_preflight": preflight, "sta_evaluations_run": 0,
            "disclosure": "No hidden candidate or oracle-answer identity is emitted.",
        }
        (private_dir / "sanitized_summary.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return

    singles: list[tuple[dict[str, str], dict[str, Any]]] = []
    for index, action in enumerate(actions, start=1):
        outcome = run(discovery, private_dir, f"single-{index:02d}", [action], [], "WEAK")
        singles.append((action, outcome))
    degraders = [
        (action, outcome) for action, outcome in singles
        if outcome["legal"] and outcome["base_wns"] is not None and outcome["wns"] is not None and outcome["wns"] < outcome["base_wns"]
    ]
    degraders.sort(key=lambda item: item[1]["wns"] - item[1]["base_wns"])
    ordered = [action for action, _ in degraders]
    weak_combinations = 0
    leave_one_out_runs = 0
    winner: dict[str, Any] | None = None
    for fault_count in range(2, min(args.max_faults, len(ordered)) + 1):
        chosen = ordered[:fault_count]
        weak = run(discovery, private_dir, f"weak-{fault_count}", chosen, [], "WEAK")
        weak_combinations += 1
        if not negative(weak):
            continue
        restored = run(discovery, private_dir, f"restore-{fault_count}", chosen, chosen, "RESTORE")
        if not (restored["legal"] and restored["wns"] is not None and restored["tns"] is not None and restored["wns"] >= 0 and restored["tns"] >= 0):
            continue
        necessary = True
        for omission in range(fault_count):
            remaining = [action for index, action in enumerate(chosen) if index != omission]
            subset = run(discovery, private_dir, f"subset-{fault_count}-{omission}", remaining, [], "WEAK")
            leave_one_out_runs += 1
            if not negative(subset):
                necessary = False
                break
        if necessary:
            winner = {"actions": chosen, "weak": weak, "restored": restored, "fault_count": fault_count}
            break
    if winner:
        (private_dir / "winner_private.json").write_text(json.dumps(winner, indent=2), encoding="utf-8")
    result = {
        "status": "ok", "operation": "private_oracle_l1_independent_multi_fault_search",
        "agent_visibility": "hidden", "reference_odb_sha256": sha256(ODB),
        "candidate_preflight": preflight,
        "single_fault_evaluations": len(singles),
        "single_fault_global_wns_degraders": len(degraders),
        "multi_fault_combinations_evaluated": weak_combinations,
        "leave_one_out_necessity_evaluations": leave_one_out_runs,
        "oracle_verified_l1_case": winner is not None,
        "summary": (
            "A private independent multi-fault L1 case exists: all required reference restores are physically legal and jointly close timing."
            if winner else
            "No minimum independent multi-fault closure was found in the declared 2–4 fault cumulative search."
        ),
        "disclosure": "No endpoint, candidate, master, combination identity, action order or raw oracle artifact is emitted.",
    }
    (private_dir / "sanitized_summary.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
