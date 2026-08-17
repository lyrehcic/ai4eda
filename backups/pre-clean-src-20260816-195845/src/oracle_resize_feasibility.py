#!/usr/bin/env python3
"""PRIVATE oracle calibration for group-A/C resize feasibility.

This program is NOT an agent tool. It may read the hidden perturbation file solely
to check whether the benchmark has a legal repair route. It never sends the hidden
instances, action list or oracle artifacts to DeepSeek/skills/formal experiments.
Run output is a sanitized feasibility summary.
"""
from __future__ import annotations

import argparse
import itertools
import json
import re
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "runs"
HIDDEN = ROOT / "cases" / "jpeg-local-derate-01" / "hidden" / "perturbation.tcl"
BASE = ROOT / "runs" / "oracle_workspace"


def call_json(script: str, args: list[str]) -> dict[str, Any]:
    proc = subprocess.run([sys.executable, str(ROOT / "src" / script), *args], cwd=ROOT, text=True, capture_output=True)
    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError as error:
        raise RuntimeError(f"{script} did not return JSON: {proc.stdout[-800:]}") from error
    if proc.returncode != 0 or payload.get("status") != "ok":
        raise RuntimeError(f"{script} failed: {payload}")
    return payload


def private_copy(run_id: str, label: str) -> str:
    """Move tool artifact out of public runs paths after oracle reads its result."""
    source = RUNS / run_id
    destination = BASE / "private_artifacts" / label
    destination.parent.mkdir(parents=True, exist_ok=True)
    if source.exists():
        shutil.move(str(source), str(destination))
    return str(destination.relative_to(ROOT))


def parse_hidden_instances() -> list[str]:
    text = HIDDEN.read_text(encoding="utf-8")
    groups = re.findall(r"get_cells\s+\{([^}]+)\}", text)
    instances: list[str] = []
    for group in groups:
        instances.extend(re.findall(r"[A-Za-z_][A-Za-z0-9_/]*", group))
    instances = list(dict.fromkeys(instances))
    if not instances:
        raise RuntimeError("oracle could not parse hidden perturbation instance set")
    return instances


def write_private_action(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="PRIVATE group-A/C resize feasibility calibration.")
    parser.add_argument("--max-evaluations", type=int, default=12)
    parser.add_argument("--state", default="runs/episodes/formal_formal-a-02/states/state_000.odb")
    args = parser.parse_args()
    run_id = datetime.now().strftime("oracle-resize-%Y%m%d-%H%M%S")
    private = BASE / run_id
    private.mkdir(parents=True, exist_ok=False)
    result: dict[str, Any]
    try:
        state = Path(args.state)
        state = state if state.is_absolute() else ROOT / state
        if not state.exists():
            raise RuntimeError(f"state does not exist: {state}")
        hidden_instances = parse_hidden_instances()
        legal: list[dict[str, Any]] = []
        for instance in hidden_instances:
            catalog = call_json("inspect_candidates_dynamic.py", ["--instance", instance, "--state", str(state.relative_to(ROOT))])
            actions = catalog.get("legal_action_templates", {}).get("resize_cell", [])
            if actions:
                # One real current-ODB equivalence candidate per hotspot is enough
                # for the fair group-A/C calibration in this library.
                legal.append(actions[0])
        evaluations: list[dict[str, Any]] = []
        best: dict[str, Any] | None = None

        def consider(kind: str, actions: list[dict[str, Any]]) -> None:
            nonlocal best
            if len(evaluations) >= args.max_evaluations:
                return
            label = f"{len(evaluations)+1:02d}-{kind}"
            action_file = private / "private_actions" / f"{label}.json"
            if kind == "single":
                write_private_action(action_file, actions[0])
                payload = call_json("preview_action.py", ["--state", str(state.relative_to(ROOT)), "--action", str(action_file.relative_to(ROOT))])
                delta_wns, delta_tns = payload.get("delta_wns_ps"), payload.get("delta_tns_ps")
            else:
                write_private_action(action_file, {"type": "resize_sequence", "actions": actions})
                payload = call_json("preview_sequence.py", ["--state", str(state.relative_to(ROOT)), "--sequence", str(action_file.relative_to(ROOT))])
                delta_wns, delta_tns = payload.get("delta_final", {}).get("wns_ps"), payload.get("delta_final", {}).get("tns_ps")
            artifact = private_copy(payload["run_id"], label)
            legal_placement = payload.get("physical_checks", {}).get("check_placement_legal")
            if legal_placement is None:
                legal_placement = payload.get("physical_checks", {}).get("step2_placement_legal") is True
            entry = {"kind": kind, "physical_legal": legal_placement, "delta_wns_ps": delta_wns, "delta_tns_ps": delta_tns, "private_artifact": artifact}
            evaluations.append(entry)
            if legal_placement and isinstance(delta_wns, (int, float)) and isinstance(delta_tns, (int, float)) and delta_wns > 0 and delta_tns >= 0:
                if best is None or delta_wns > best["delta_wns_ps"]:
                    best = entry

        for action in legal:
            consider("single", [action])
        for pair in itertools.combinations(legal, 2):
            consider("sequence", list(pair))

        result = {
            "status": "ok",
            "operation": "private_oracle_resize_feasibility",
            "agent_visibility": "hidden",
            "action_space": "A_resize_only_plus_C_two_step_resize_sequence",
            "state_sha256": __import__("hashlib").sha256(state.read_bytes()).hexdigest(),
            "evaluations_run": len(evaluations),
            "evaluation_budget": args.max_evaluations,
            "feasible_resize_path_exists": best is not None,
            "best_result": ({k: v for k, v in best.items() if k != "private_artifact"} if best else None),
            "summary": {"legal_previews": sum(1 for e in evaluations if e["physical_legal"]), "positive_or_nonregressing_previews": sum(1 for e in evaluations if isinstance(e["delta_wns_ps"], (int, float)) and isinstance(e["delta_tns_ps"], (int, float)) and e["delta_wns_ps"] > 0 and e["delta_tns_ps"] >= 0)},
            "disclosure": "No hidden instance names, candidate actions, action order, or raw oracle artifacts are emitted. They remain in oracle_workspace/private_artifacts and must not be supplied to the agent.",
        }
        (private / "sanitized_summary.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    except Exception as error:
        result = {"status": "error", "operation": "private_oracle_resize_feasibility", "error": str(error)}
    print(json.dumps(result, indent=2, ensure_ascii=False))
    if result["status"] == "error":
        raise SystemExit(2)


if __name__ == "__main__":
    main()
