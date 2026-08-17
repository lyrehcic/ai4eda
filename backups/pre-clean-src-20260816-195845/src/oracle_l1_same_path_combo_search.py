#!/usr/bin/env python3
"""PRIVATE same-path additive L1 multi-fault oracle.

L1 uses multiple directly reversible drive weakenings from one clean-reference
critical endpoint group.  The perturbations add delay on the same timing
region, while restore actions are explicit, physical, and order-independent.
The acceptance gate requires that no single restore closes timing but restoring
the full chosen set does.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
ODB = Path("/mnt/d/OpenROAD/OpenROAD-flow-scripts/flow/results/asap7/jpeg/base/6_final.odb")
PRIVATE_ROOT = ROOT / "runs" / "oracle_workspace" / "private_l1_same_path_combo"
DISCOVERY_MODULE = Path(__file__).with_name("oracle_l1_reference_path_search.py")


def sha256(path: Path) -> str:
    import hashlib
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def import_discovery() -> Any:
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
    patterns = [r"\bwns\s+(?:max\s+)?(-?\d+(?:\.\d+)?)", r"worst\s+slack(?:\s+max)?\s+(-?\d+(?:\.\d+)?)"]
    if kind == "tns":
        patterns = [r"\btns\s+(?:max\s+)?(-?\d+(?:\.\d+)?)", r"total\s+negative\s+slack\s+(-?\d+(?:\.\d+)?)"]
    for pattern in patterns:
        found = re.search(pattern, section.group(1), flags=re.IGNORECASE)
        if found:
            return float(found.group(1))
    return None


def tcl_for(weak_actions: list[dict[str, str]], restore_actions: list[dict[str, str]], label: str) -> str:
    weak_lines: list[str] = []
    for action in weak_actions:
        weak_lines += [
            f"if {{[catch {{replace_cell {action['instance']} {action['weak_master']}}} weak_replace_error]}} {{ puts \"ORACLE|WEAK_REPLACE|0\"; exit 2 }}",
            "puts \"ORACLE|WEAK_REPLACE|1\"",
            "detailed_placement -max_displacement 5",
            "if {[catch {check_placement} placement_error]} { puts \"ORACLE|WEAK_PLACEMENT|0\"; exit 2 }",
            "puts \"ORACLE|WEAK_PLACEMENT|1\"",
        ]
    restore_lines: list[str] = []
    for action in restore_actions:
        restore_lines += [
            f"replace_cell {action['instance']} {action['reference_master']}",
            "detailed_placement -max_displacement 5",
            "if {[catch {check_placement} placement_error]} { puts \"ORACLE|PLACEMENT|0\"; exit 2 }",
        ]
    weak_block = "\n".join(weak_lines)
    restore_block = "\n".join(restore_lines)
    return f'''set ::env(LIB_FILES) [glob /OpenROAD-flow-scripts/flow/platforms/asap7/lib/NLDM/asap7sc7p5t*RVT*FF*nldm*lib*]
set ::env(REPORTS_DIR) /workspace/agent/runs/oracle_workspace/private_l1_same_path_combo
set ::env(SKIP_REPORT_METRICS) 1
source /OpenROAD-flow-scripts/flow/scripts/util.tcl
source /OpenROAD-flow-scripts/flow/scripts/read_liberty.tcl
read_db /workspace/orfs/flow/results/asap7/jpeg/base/6_final.odb
read_sdc /workspace/orfs/flow/results/asap7/jpeg/base/6_final.sdc
read_spef /workspace/orfs/flow/results/asap7/jpeg/base/6_final.spef
source /OpenROAD-flow-scripts/flow/platforms/asap7/setRC.tcl
puts "ORACLE|BASE_WNS"
report_wns -digits 6
puts "ORACLE|BASE_TNS"
report_tns -digits 6
remove_fillers
{weak_block}
{restore_block}
puts "ORACLE|{label}_WNS"
report_wns -digits 6
puts "ORACLE|{label}_TNS"
report_tns -digits 6
exit
'''


def run(discovery: Any, private_dir: Path, tag: str, weak: list[dict[str, str]], restore: list[dict[str, str]], label: str) -> dict[str, Any]:
    code, log = discovery.run_tcl(private_dir, tag, tcl_for(weak, restore, label))
    return {
        "returncode": code,
        "legal": code == 0 and "ORACLE|PLACEMENT|0" not in log,
        "weak_replace_ok": "ORACLE|WEAK_REPLACE|1" in log,
        "weak_placement_ok": "ORACLE|WEAK_PLACEMENT|1" in log,
        "base_wns": metric(log, "BASE_WNS", "wns"),
        "base_tns": metric(log, "BASE_TNS", "tns"),
        "wns": metric(log, f"{label}_WNS", "wns"),
        "tns": metric(log, f"{label}_TNS", "tns"),
    }


def negative(result: dict[str, Any]) -> bool:
    return result["legal"] and result["wns"] is not None and result["tns"] is not None and (result["wns"] < 0 or result["tns"] < 0)


def drive_strength(master: str) -> int:
    match = re.search(r"x(\d+)(?=_ASAP7_75t_R$)", master)
    return int(match.group(1)) if match else 0


def choose_path_pool(candidates: list[dict[str, str]], max_candidates: int) -> list[dict[str, str]]:
    groups: dict[str, list[dict[str, str]]] = {}
    for candidate in candidates:
        groups.setdefault(candidate["endpoint_group"], []).append(candidate)
    # L1 perturbations must target the actual clean-reference WNS-critical path,
    # not merely the path with the most resize-able cells.
    selected_group = min(
        groups,
        key=lambda group: min(float(item.get("reference_path_slack", float("inf"))) for item in groups[group]),
    )
    unique: dict[str, dict[str, str]] = {}
    for candidate in groups[selected_group]:
        unique.setdefault(candidate["instance"], candidate)
    return sorted(
        unique.values(),
        key=lambda item: (-drive_strength(item["reference_master"]), item["instance"]),
    )[:max_candidates]


def main() -> None:
    parser = argparse.ArgumentParser(description="PRIVATE same-path additive multi-fault L1 oracle.")
    parser.add_argument("--max-candidates", type=int, default=16)
    parser.add_argument("--max-faults", type=int, default=4, choices=(2, 3, 4))
    parser.add_argument("--catalog-only", action="store_true")
    parser.add_argument("--single-only", action="store_true", help="Return aggregate single-weakening diagnostics without cumulative searches.")
    parser.add_argument("--bulk-only", action="store_true", help="Apply the strongest same-path weakenings together and report their aggregate timing effect.")
    parser.add_argument("--bulk-size", type=int, default=10, help="Maximum strongest same-path weakenings in bulk-only mode.")
    args = parser.parse_args()
    if not ODB.is_file() or not DISCOVERY_MODULE.is_file():
        raise SystemExit("error: clean reference or private discovery module is missing")
    discovery = import_discovery()
    private_dir = PRIVATE_ROOT / datetime.now().strftime("l1-%Y%m%d-%H%M%S")
    private_dir.mkdir(parents=True, exist_ok=False)
    candidates = discovery.discover(private_dir)
    path_pool = choose_path_pool(candidates, args.max_candidates)
    drive_values = [drive_strength(candidate["reference_master"]) for candidate in path_pool]
    selected_path_slacks = [float(candidate.get("reference_path_slack", float("inf"))) for candidate in path_pool]
    preflight = {
        "reference_path_candidates_discovered": len(candidates),
        "same_path_candidates_sampled": len(path_pool),
        "same_path_reference_drive_min": min(drive_values) if drive_values else 0,
        "same_path_reference_drive_max": max(drive_values) if drive_values else 0,
        "selected_path_reference_slack_ps": round(min(selected_path_slacks) * 1e12, 6) if selected_path_slacks else None,
        "max_faults_requested": args.max_faults,
        "disclosure": "Counts only; endpoint, instance, master and action identities remain private.",
    }
    if args.catalog_only:
        result = {
            "status": "ok", "operation": "private_oracle_l1_same_path_catalog", "agent_visibility": "hidden",
            "reference_odb_sha256": sha256(ODB), "candidate_preflight": preflight, "sta_evaluations_run": 0,
            "disclosure": "No hidden candidate or oracle-answer identity is emitted.",
        }
        (private_dir / "sanitized_summary.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return

    if args.bulk_only:
        bulk_actions = path_pool[: min(args.bulk_size, len(path_pool))]
        bulk = run(discovery, private_dir, "bulk-weak", bulk_actions, [], "WEAK")
        delta_wns = None
        delta_tns = None
        if bulk["base_wns"] is not None and bulk["wns"] is not None:
            delta_wns = round(bulk["wns"] - bulk["base_wns"], 6)
        if bulk["base_tns"] is not None and bulk["tns"] is not None:
            delta_tns = round(bulk["tns"] - bulk["base_tns"], 6)
        result = {
            "status": "ok", "operation": "private_oracle_l1_same_path_bulk_weakening",
            "agent_visibility": "hidden", "reference_odb_sha256": sha256(ODB),
            "candidate_preflight": preflight,
            "bulk_faults_applied": len(bulk_actions),
            "bulk_physical_legal": bulk["legal"],
            "bulk_wns_delta_ps": delta_wns,
            "bulk_tns_delta_ps": delta_tns,
            "bulk_creates_violation": negative(bulk),
            "disclosure": "No endpoint, candidate, master, action set or raw oracle artifact is emitted.",
        }
        (private_dir / "sanitized_summary.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return

    singles: list[tuple[dict[str, str], dict[str, Any]]] = []
    for index, action in enumerate(path_pool, start=1):
        outcome = run(discovery, private_dir, f"single-{index:02d}", [action], [], "WEAK")
        singles.append((action, outcome))
    degraders = [
        (action, outcome) for action, outcome in singles
        if outcome["legal"] and outcome["base_wns"] is not None and outcome["wns"] is not None and outcome["wns"] < outcome["base_wns"]
    ]
    degraders.sort(key=lambda item: item[1]["wns"] - item[1]["base_wns"])
    ordered = [action for action, _ in degraders]
    parsed_singles = [outcome for _, outcome in singles if outcome["base_wns"] is not None and outcome["wns"] is not None]
    deltas = [outcome["wns"] - outcome["base_wns"] for outcome in parsed_singles]
    single_diagnostic = {
        "physical_legal": sum(1 for _, outcome in singles if outcome["legal"]),
        "weak_replace_ok": sum(1 for _, outcome in singles if outcome["weak_replace_ok"]),
        "weak_placement_ok": sum(1 for _, outcome in singles if outcome["weak_placement_ok"]),
        "metrics_parsed": len(parsed_singles),
        "replace_failed": sum(1 for _, outcome in singles if not outcome["weak_replace_ok"]),
        "placement_failed": sum(1 for _, outcome in singles if outcome["weak_replace_ok"] and not outcome["weak_placement_ok"]),
        "metric_missing_after_legal": sum(1 for _, outcome in singles if outcome["legal"] and (outcome["base_wns"] is None or outcome["wns"] is None)),
        "delta_wns_ps_min": round(min(deltas), 4) if deltas else None,
        "delta_wns_ps_max": round(max(deltas), 4) if deltas else None,
    }
    if args.single_only:
        result = {
            "status": "ok", "operation": "private_oracle_l1_same_path_single_action_diagnostic",
            "agent_visibility": "hidden", "reference_odb_sha256": sha256(ODB),
            "candidate_preflight": preflight, "single_fault_evaluations": len(singles),
            "single_fault_global_wns_degraders": len(degraders),
            "single_action_diagnostic": single_diagnostic,
            "disclosure": "No endpoint, candidate, master, action identity or raw oracle artifact is emitted.",
        }
        (private_dir / "sanitized_summary.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return
    combination_evaluations = 0
    one_restore_checks = 0
    winner: dict[str, Any] | None = None
    for count in range(2, min(args.max_faults, len(ordered)) + 1):
        chosen = ordered[:count]
        weak = run(discovery, private_dir, f"weak-{count}", chosen, [], "WEAK")
        combination_evaluations += 1
        if not negative(weak):
            continue
        full_restore = run(discovery, private_dir, f"restore-all-{count}", chosen, chosen, "RESTORE")
        closes = full_restore["legal"] and full_restore["wns"] is not None and full_restore["tns"] is not None and full_restore["wns"] >= 0 and full_restore["tns"] >= 0
        if not closes:
            continue
        # L1 is multi-step only if no first restore alone closes the weak state.
        first_restore_nonclosing = True
        for restore_index, action in enumerate(chosen):
            after_one = run(discovery, private_dir, f"one-restore-{count}-{restore_index}", chosen, [action], "RESTORE")
            one_restore_checks += 1
            if not negative(after_one):
                first_restore_nonclosing = False
                break
        if first_restore_nonclosing:
            winner = {"actions": chosen, "weak": weak, "full_restore": full_restore, "fault_count": count}
            break
    if winner:
        (private_dir / "winner_private.json").write_text(json.dumps(winner, indent=2), encoding="utf-8")
    result = {
        "status": "ok", "operation": "private_oracle_l1_same_path_multi_fault_search", "agent_visibility": "hidden",
        "reference_odb_sha256": sha256(ODB), "candidate_preflight": preflight,
        "single_fault_evaluations": len(singles),
        "single_fault_global_wns_degraders": len(degraders),
        "single_action_diagnostic": single_diagnostic,
        "cumulative_combinations_evaluated": combination_evaluations,
        "one_restore_nonclosure_checks": one_restore_checks,
        "oracle_verified_l1_case": winner is not None,
        "summary": (
            "A private same-path L1 case exists: multiple independent restore actions are required before timing closes."
            if winner else
            "No same-path multi-fault L1 closure was found in the declared 2–4 cumulative weak-action search."
        ),
        "disclosure": "No endpoint, candidate, master, action set, restore order or raw oracle artifact is emitted.",
    }
    (private_dir / "sanitized_summary.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
