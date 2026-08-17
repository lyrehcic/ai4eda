#!/usr/bin/env python3
"""PRIVATE repair-first oracle search for a two-step solvable local-derate case.

The script is deliberately excluded from agent tool contracts. It constructs temporary
late-cell-delay derate scenarios, evaluates A, B and A->B with the same OpenROAD
operations available to the agent, and emits only a sanitised feasibility result.
Private candidate/action/derate details remain below oracle_workspace/private.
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
BASE_SDC = ORFS / "flow/results/asap7/jpeg/base/6_final.sdc"
BASE_SPEF = ORFS / "flow/results/asap7/jpeg/base/6_final.spef"
RUNS = ROOT / "runs"
PRIVATE = ROOT / "oracle_workspace" / "private_pair_search"
DEFAULT_STATE = ROOT / "runs" / "episodes" / "formal_formal-a-02" / "states" / "state_000.odb"
# This is a private seed path from baseline exploration. It is NOT placed in agent context.
DEFAULT_SEED = ["u29720", "u29722", "u29729", "u29730", "u29731", "u29732", "u29733", "u29736", "u29737", "u29738", "u29739", "u29740"]


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def run_catalog(instance: str, state_relative: str) -> list[dict[str, Any]]:
    cmd = ["python3", str(ROOT / "src" / "inspect_candidates_dynamic.py"), "--instance", instance, "--state", state_relative]
    proc = subprocess.run(cmd, cwd=ROOT, text=True, capture_output=True)
    if proc.returncode != 0:
        return []
    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError:
        return []
    return payload.get("legal_action_templates", {}).get("resize_cell", [])


def tcl_for(derate_instances: list[str], factor: float, actions: list[dict[str, Any]]) -> str:
    derate = " ".join(derate_instances)
    action_lines = []
    for index, action in enumerate(actions, start=1):
        action_lines += [
            f"replace_cell {action['instance']} {action['target_master']}",
            "remove_fillers",
            "detailed_placement -max_displacement 5",
            "if {[catch {check_placement} placement_err]} { puts \"ORACLE|PLACEMENT|0\"; puts $placement_err; exit 2 }",
            f"puts \"ORACLE|STEP|{index}\"",
            "puts \"ORACLE|WNS\"",
            "report_wns",
            "puts \"ORACLE|TNS\"",
            "report_tns",
        ]
    action_block = "\n".join(action_lines)
    return f'''set ::env(LIB_FILES) [glob /OpenROAD-flow-scripts/flow/platforms/asap7/lib/NLDM/asap7sc7p5t*RVT*FF*nldm*lib*]
set ::env(REPORTS_DIR) /workspace/oracle
set ::env(SKIP_REPORT_METRICS) 1
source /OpenROAD-flow-scripts/flow/scripts/util.tcl
source /OpenROAD-flow-scripts/flow/scripts/read_liberty.tcl
puts "ORACLE|STAGE|LIBRARIES_READY"
read_db /workspace/orfs/flow/results/asap7/jpeg/base/6_final.odb
puts "ORACLE|STAGE|DB_LOADED"
read_sdc /workspace/orfs/flow/results/asap7/jpeg/base/6_final.sdc
puts "ORACLE|STAGE|SDC_LOADED"
source /OpenROAD-flow-scripts/flow/platforms/asap7/setRC.tcl
read_spef /workspace/orfs/flow/results/asap7/jpeg/base/6_final.spef
puts "ORACLE|STAGE|SPEF_LOADED"
set_timing_derate -late -cell_delay {factor} [get_cells {{{derate}}}]
puts "ORACLE|STAGE|DERATE_APPLIED"
puts "ORACLE|PLACEMENT|1"
puts "ORACLE|BASE_WNS"
report_wns
puts "ORACLE|BASE_TNS"
report_tns
{action_block}
exit
'''


def parse_metric_values(log: str, label: str) -> list[float]:
    """Extract sentinel-bounded OpenROAD timing reports and return ps values.

    OpenROAD prints a labelled report line (rather than a bare numeric return)
    after `report_wns` and `report_tns`; each ORACLE sentinel bounds one report.
    """
    sections = re.findall(
        rf"ORACLE\|{re.escape(label)}\s*\r?\n(.*?)(?=ORACLE\||\Z)",
        log,
        flags=re.IGNORECASE | re.DOTALL,
    )
    patterns = (
        [r"worst\s+slack(?:\s+max)?\s+(-?\d+(?:\.\d+)?)", r"wns\s+(?:max\s+)?(-?\d+(?:\.\d+)?)"]
        if label.endswith("WNS") or label == "WNS"
        else [r"(?:^|\n)\s*tns\s+(?:max\s+)?(-?\d+(?:\.\d+)?)", r"total\s+negative\s+slack\s+(-?\d+(?:\.\d+)?)"]
    )
    values: list[float] = []
    for section in sections:
        parsed = False
        for pattern in patterns:
            match = re.search(pattern, section, flags=re.IGNORECASE)
            if match:
                values.append(float(match.group(1)))  # This OpenROAD build reports WNS/TNS in ps.
                parsed = True
                break
        if not parsed:
            # Each `section` is delimited by an ORACLE timing sentinel and contains
            # one report only.  This captures harmless renderer variations such as
            # `wns max -6.08` without searching the surrounding tool log.
            fallback = re.search(r"(?<![\w.])[-+]?\d+(?:\.\d+)?", section)
            if fallback:
                values.append(float(fallback.group(0)))
    return values


def parse_metric(log: str, label: str) -> float | None:
    values = parse_metric_values(log, label)
    return values[-1] if values else None


def sanitised_diagnostic(log: str, returncode: int) -> dict[str, Any]:
    """Return only lifecycle evidence; never return private targets/actions/factors."""
    stage_names = ["LIBRARIES_READY", "DB_LOADED", "SDC_LOADED", "SPEF_LOADED", "DERATE_APPLIED"]
    stages = {name: f"ORACLE|STAGE|{name}" in log for name in stage_names}
    sentinels = {label: f"ORACLE|{label}" in log for label in ("PLACEMENT|1", "BASE_WNS", "BASE_TNS")}
    excerpts: dict[str, str] = {}
    for label in ("BASE_WNS", "BASE_TNS"):
        match = re.search(rf"ORACLE\|{label}\s*\r?\n(.*?)(?=ORACLE\||\Z)", log, flags=re.DOTALL)
        if match:
            excerpt = re.sub(r"\s+", " ", match.group(1)).strip()
            excerpts[label.lower()] = excerpt[:500]
    error_lines = [line.strip() for line in log.splitlines() if re.search(r"(?:^Error:|\[ERROR|\bERROR\b)", line)]
    return {
        "returncode": returncode,
        "stages_reached": stages,
        "sentinels_reached": sentinels,
        "timing_report_excerpts": excerpts,
        "error_lines": error_lines[-5:],
        "disclosure": "Contains only tool lifecycle and timing-report text; private target/action/factor data is excluded.",
    }


def evaluate(private_dir: Path, tag: str, derate_instances: list[str], factor: float, actions: list[dict[str, Any]]) -> dict[str, Any]:
    tcl = private_dir / f"{tag}.tcl"
    tcl.write_text(tcl_for(derate_instances, factor, actions), encoding="utf-8")
    cmd = [
        "docker", "run", "--rm", "-u", f"{os.getuid()}:{os.getgid()}",
        "-v", f"{ORFS}:/workspace/orfs", "-v", f"{ROOT}:/workspace/agent",
        "-w", "/workspace/agent", "openroad/orfs", "bash", "-lc",
        f"source /OpenROAD-flow-scripts/env.sh && openroad -exit /workspace/agent/{tcl.relative_to(ROOT)}",
    ]
    proc = subprocess.run(cmd, cwd=ROOT, text=True, capture_output=True)
    log = proc.stdout + proc.stderr
    (private_dir / f"{tag}.log").write_text(log, encoding="utf-8")
    final_label = f"WNS" if len(actions) == 1 else "WNS"
    final_wns = parse_metric(log, final_label)
    final_tns = parse_metric(log, "TNS")
    if len(actions) == 2:
        # The sequence emits one sentinel-bounded report after each atomic action.
        wns_values = parse_metric_values(log, "WNS")
        tns_values = parse_metric_values(log, "TNS")
        final_wns = wns_values[-1] if wns_values else None
        final_tns = tns_values[-1] if tns_values else None
    base_wns = parse_metric(log, "BASE_WNS")
    base_tns = parse_metric(log, "BASE_TNS")
    legal = "ORACLE|PLACEMENT|0" not in log and proc.returncode == 0
    return {"legal": legal, "base_wns_ps": base_wns, "base_tns_ps": base_tns, "wns_ps": final_wns, "tns_ps": final_tns, "returncode": proc.returncode, "diagnostic": sanitised_diagnostic(log, proc.returncode)}


def qualifies(base: dict[str, Any], a: dict[str, Any], b: dict[str, Any], pair: dict[str, Any]) -> bool:
    values = [base["base_wns_ps"], base["base_tns_ps"], a["wns_ps"], a["tns_ps"], b["wns_ps"], b["tns_ps"], pair["wns_ps"], pair["tns_ps"]]
    if any(v is None for v in values) or not all(x["legal"] for x in (a, b, pair)):
        return False
    # Base must be negative; neither individual action closes; sequence closes.
    return (base["base_wns_ps"] < 0 and base["base_tns_ps"] < 0 and
            (a["wns_ps"] < 0 or a["tns_ps"] < 0) and
            (b["wns_ps"] < 0 or b["tns_ps"] < 0) and
            pair["wns_ps"] >= 0 and pair["tns_ps"] >= 0 and
            pair["wns_ps"] > base["base_wns_ps"] and pair["tns_ps"] >= base["base_tns_ps"])


def classify_failure(base: dict[str, Any], a: dict[str, Any], b: dict[str, Any], pair: dict[str, Any]) -> str:
    """Classify one evaluated scenario without disclosing its private identity."""
    metric_values = [a["wns_ps"], a["tns_ps"], b["wns_ps"], b["tns_ps"], pair["wns_ps"], pair["tns_ps"]]
    if any(value is None for value in metric_values) or not all(result["legal"] for result in (a, b, pair)):
        return "invalid_or_unparsed_evaluation"
    a_closed = a["wns_ps"] >= 0 and a["tns_ps"] >= 0
    b_closed = b["wns_ps"] >= 0 and b["tns_ps"] >= 0
    sequence_closed = pair["wns_ps"] >= 0 and pair["tns_ps"] >= 0
    sequence_improves = pair["wns_ps"] > base["base_wns_ps"] and pair["tns_ps"] >= base["base_tns_ps"]
    if sequence_closed and (a_closed or b_closed):
        return "single_step_already_closes"
    if sequence_improves and not sequence_closed:
        return "sequence_improves_but_does_not_close"
    if not sequence_improves:
        return "sequence_nonimproving_or_regresses"
    return "other_hard_gate_failure"


def main() -> None:
    parser = argparse.ArgumentParser(description="PRIVATE two-step repair-first resize/derate search.")
    parser.add_argument("--max-pairs", type=int, default=8)
    parser.add_argument("--factors", default="1.05,1.08,1.10,1.12,1.15,1.18,1.20,1.25")
    parser.add_argument("--seed-instances", default=",".join(DEFAULT_SEED))
    parser.add_argument("--state", default=str(DEFAULT_STATE.relative_to(ROOT)), help="Project-relative immutable ODB used only for private candidate discovery")
    parser.add_argument("--diagnose", action="store_true", help="Emit a sanitised lifecycle diagnostic for the first private base scenario")
    parser.add_argument("--catalog-preflight", action="store_true", help="Emit aggregate all-candidate coverage only; do not run STA evaluations")
    args = parser.parse_args()
    private_dir = PRIVATE / datetime.now().strftime("search-%Y%m%d-%H%M%S")
    private_dir.mkdir(parents=True, exist_ok=False)
    result: dict[str, Any]
    try:
        factors = [float(x.strip()) for x in args.factors.split(",")]
        seeds = [x.strip() for x in args.seed_instances.split(",") if x.strip()]
        state_path = Path(args.state)
        state_path = state_path if state_path.is_absolute() else ROOT / state_path
        if not state_path.is_file():
            raise RuntimeError(f"candidate-discovery state does not exist: {state_path}")
        state_relative = str(state_path.resolve().relative_to(ROOT.resolve()))
        catalogs: dict[str, list[dict[str, Any]]] = {}
        for inst in seeds:
            catalog_actions = run_catalog(inst, state_relative)
            if catalog_actions:
                catalogs[inst] = catalog_actions
        # The legacy adjacent-pair search uses the first candidate only.  Preserve
        # it as a baseline while reporting the full private candidate coverage.
        actions = {inst: catalog[0] for inst, catalog in catalogs.items()}
        # Only true path-neighbour pairs, based on the supplied private seed ordering.
        pair_nodes = [(a, b) for a, b in zip(seeds, seeds[1:]) if a in actions and b in actions][:args.max_pairs]
        pairs = [(actions[a], actions[b]) for a, b in pair_nodes]
        if not pairs:
            raise RuntimeError(f"candidate preflight formed zero topology pairs from {len(actions)} action-bearing seed instances")
        candidate_counts = [len(catalog) for catalog in catalogs.values()]
        candidate_preflight = {
            "action_bearing_nodes": len(catalogs),
            "total_legal_resize_candidates": sum(candidate_counts),
            "candidates_per_node_min": min(candidate_counts),
            "candidates_per_node_max": max(candidate_counts),
            "connected_pair_nodes": len(pair_nodes),
            "connected_pair_candidate_combinations": sum(len(catalogs[a]) * len(catalogs[b]) for a, b in pair_nodes),
            "disclosure": "Aggregate counts only; node identities and candidate cells remain private.",
        }
        if args.catalog_preflight:
            result = {
                "status": "ok",
                "operation": "private_oracle_candidate_coverage_preflight",
                "agent_visibility": "hidden",
                "base_odb_sha256": sha256(BASE_ODB),
                "candidate_catalog_preflight": candidate_preflight,
                "sta_evaluations_run": 0,
                "disclosure": "No target instance, candidate cell, derate factor, action order, or raw oracle artifact is emitted.",
            }
            (private_dir / "sanitized_summary.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
            print(json.dumps(result, indent=2, ensure_ascii=False))
            return
        tested = 0
        base_preflight = {"attempted": 0, "negative": 0, "nonnegative": 0, "unparsed": 0, "min_wns_ps": None, "max_wns_ps": None}
        failure_modes = {
            "single_step_already_closes": 0,
            "sequence_improves_but_does_not_close": 0,
            "sequence_nonimproving_or_regresses": 0,
            "invalid_or_unparsed_evaluation": 0,
            "other_hard_gate_failure": 0,
        }
        first_diagnostic: dict[str, Any] | None = None
        winner: dict[str, Any] | None = None
        for pair_idx, (a_action, b_action) in enumerate(pairs, start=1):
            derate_set = [a_action["instance"], b_action["instance"]]
            for factor in factors:
                tag = f"p{pair_idx:02d}-f{factor:.2f}".replace(".", "p")
                base = evaluate(private_dir, tag + "-base", derate_set, factor, [])
                if args.diagnose and first_diagnostic is None:
                    first_diagnostic = base["diagnostic"]
                # Record only aggregate preflight statistics; targets/factors stay private.
                base_preflight["attempted"] += 1
                if base["base_wns_ps"] is None:
                    base_preflight["unparsed"] += 1
                    continue
                value = base["base_wns_ps"]
                base_preflight["min_wns_ps"] = value if base_preflight["min_wns_ps"] is None else min(base_preflight["min_wns_ps"], value)
                base_preflight["max_wns_ps"] = value if base_preflight["max_wns_ps"] is None else max(base_preflight["max_wns_ps"], value)
                if value >= 0:
                    base_preflight["nonnegative"] += 1
                    continue
                base_preflight["negative"] += 1
                single_a = evaluate(private_dir, tag + "-a", derate_set, factor, [a_action])
                single_b = evaluate(private_dir, tag + "-b", derate_set, factor, [b_action])
                sequence = evaluate(private_dir, tag + "-ab", derate_set, factor, [a_action, b_action])
                tested += 1
                if qualifies(base, single_a, single_b, sequence):
                    winner = {"pair": [a_action, b_action], "derate_instances": derate_set, "factor": factor, "base": base, "a": single_a, "b": single_b, "sequence": sequence}
                    break
                failure_modes[classify_failure(base, single_a, single_b, sequence)] += 1
            if winner:
                break
        if winner:
            (private_dir / "winner_private.json").write_text(json.dumps(winner, indent=2), encoding="utf-8")
        result = {
            "status": "ok", "operation": "private_oracle_two_step_pair_search", "agent_visibility": "hidden",
            "base_odb_sha256": sha256(BASE_ODB), "candidate_actions_found": len(actions), "topology_pairs_formed": len(pairs), "pairs_examined": min(len(pairs), args.max_pairs), "candidate_catalog_preflight": candidate_preflight, "base_preflight": base_preflight, "pair_factor_scenarios_evaluated": tested, "failure_modes": failure_modes,
            "oracle_verified_two_step_case": winner is not None,
            "summary": ("A legal two-step closure candidate exists and is retained only in private oracle storage." if winner else "No qualifying two-step resize case was found in the declared private seed/pair/factor search."),
            "disclosure": "No target instance, candidate cell, derate factor, action order, raw logs or oracle artifacts are emitted.",
        }
        if args.diagnose:
            result["sanitised_diagnostic"] = first_diagnostic
        (private_dir / "sanitized_summary.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    except Exception as error:
        result = {"status": "error", "operation": "private_oracle_two_step_pair_search", "error": str(error)}
    print(json.dumps(result, indent=2, ensure_ascii=False))
    if result["status"] == "error":
        raise SystemExit(2)


if __name__ == "__main__":
    main()
