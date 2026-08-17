#!/usr/bin/env python3
"""Read-only ECO episode proposal controller.

`propose` is deliberately not an executor: it observes the current immutable
snapshot, retrieves bounded memory, expands one local cone, and returns an
action mask plus a preview-only proposal.  It never calls preview_action,
commit_resize, replace_cell, insert_buffer, or writes an ODB.
"""

import argparse
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
RUNS_DIR = ROOT / "runs"
CONFIG_PATH = ROOT / "configs" / "jpeg-local-derate-01-public.json"


def relative(path: Path) -> str:
    return str(path.resolve().relative_to(ROOT.resolve()))


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def episode_root(episode_id: str) -> Path:
    return RUNS_DIR / "episodes" / episode_id


def run_json(script: str, args: list[str]) -> dict[str, Any]:
    process = subprocess.run(
        [sys.executable, str(ROOT / "src" / script), *args],
        cwd=ROOT,
        text=True,
        capture_output=True,
    )
    try:
        output = json.loads(process.stdout)
    except json.JSONDecodeError as error:
        raise RuntimeError(f"{script} did not return JSON: {process.stdout[-400:]}") from error
    if process.returncode != 0 or output.get("status") != "ok":
        raise RuntimeError(f"{script} failed: {output}")
    return output


def state_record(manifest: dict[str, Any]) -> dict[str, Any]:
    return manifest["states"][manifest["current_state_index"]]


def action_key(action: dict[str, Any]) -> str:
    if action.get("type") == "resize_cell":
        return f"resize_cell|{action.get('instance')}|{action.get('target_master')}"
    if action.get("type") == "insert_buffer":
        return "insert_buffer|" + json.dumps(action, sort_keys=True)
    return json.dumps(action, sort_keys=True)


def current_state_preview_history(current_state: dict[str, Any]) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for path in RUNS_DIR.glob("**/preview.json"):
        try:
            preview = read_json(path)
        except (json.JSONDecodeError, OSError):
            continue
        state = preview.get("state", {})
        if state.get("sha256") != current_state.get("sha256") or state.get("path") != current_state.get("path"):
            continue
        action = preview.get("action", {})
        if not action.get("type"):
            continue
        records.append(
            {
                "artifact": relative(path),
                "action": action,
                "action_key": action_key(action),
                "status": preview.get("status"),
                "delta_wns_ps": preview.get("delta_wns_ps"),
                "delta_tns_ps": preview.get("delta_tns_ps"),
                "physical_legal": preview.get("physical_checks", {}).get("check_placement_legal"),
            }
        )
    return sorted(records, key=lambda item: item["artifact"])


def extract_frontier(cone: dict[str, Any]) -> list[dict[str, str]]:
    targets: dict[str, str] = {}
    for path in cone.get("local_max_path_summaries", []):
        through = path.get("through_target", {})
        for label in ("immediate_upstream", "immediate_downstream"):
            point = through.get(label, {})
            instance = point.get("instance")
            if instance and instance != cone.get("target_instance"):
                targets[instance] = label
    for summary in cone.get("connected_net_summaries", {}).values():
        for load in summary.get("load_pins", []):
            pin = load.get("pin", "")
            instance = pin.rsplit("/", 1)[0] if "/" in pin else ""
            if instance and instance != cone.get("target_instance"):
                targets.setdefault(instance, "shared_net_load")
    return [{"instance": name, "reason": reason} for name, reason in sorted(targets.items())][:8]


def choose_target(observation: dict[str, Any], failed_keys: set[str]) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    arcs = observation.get("ranked_critical_cell_arcs", [])
    # A candidate is not excluded just because a different instance failed.  Only
    # after its own current-ODB catalog is known can its resize action be deduped.
    return (arcs[0] if arcs else None), arcs


def propose(episode_id: str) -> dict[str, Any]:
    config = read_json(CONFIG_PATH)
    manifest_path = episode_root(episode_id) / "manifest.json"
    if not manifest_path.is_file():
        raise FileNotFoundError(f"episode does not exist: {episode_id}")
    manifest = read_json(manifest_path)
    current = state_record(manifest)
    state_path = current["path"]
    controller_dir = episode_root(episode_id) / "controller"
    contexts_dir = controller_dir / "contexts"
    contexts_dir.mkdir(parents=True, exist_ok=True)
    controller_path = controller_dir / "controller_state.json"
    controller = read_json(controller_path) if controller_path.exists() else {
        "observation_calls": 0,
        "proposals": 0,
        "history": [],
    }
    if controller["observation_calls"] + 3 > config["actions"]["max_observation_calls"]:
        return {
            "status": "budget_exhausted",
            "operation": "propose",
            "episode_id": episode_id,
            "reason": "proposal needs global observe + local cone + candidate catalog (3 observation calls)",
            "controller": controller,
        }

    observation = run_json("observe_dynamic.py", ["--state", state_path])
    verified_skills = run_json(
        "skill_memory.py",
        ["retrieve", "--case-id", config["case_id"], "--design", config["design"], "--platform", config["platform"], "--limit", "4"],
    )
    reference_knowledge = run_json("knowledge_memory.py", [])
    current_previews = current_state_preview_history(current)
    failed_keys = {
        record["action_key"]
        for record in current_previews
        if record["status"] == "ok" and isinstance(record["delta_wns_ps"], (int, float)) and record["delta_wns_ps"] <= 0
    }

    # Inspect targets in descending visible cell-arc delay order until one has an
    # untried legal resize candidate. This is an explicit, bounded local expansion.
    selected_arc: dict[str, Any] | None = None
    selected_cone: dict[str, Any] | None = None
    selected_catalog: dict[str, Any] | None = None
    rejected_targets: list[dict[str, str]] = []
    for arc in observation.get("ranked_critical_cell_arcs", [])[:6]:
        instance = arc.get("instance")
        if not instance:
            continue
        cone = run_json("inspect_local_cone_dynamic.py", ["--instance", instance, "--state", state_path])
        catalog = run_json("inspect_candidates_dynamic.py", ["--instance", instance, "--state", state_path])
        controller["observation_calls"] += 2
        resize_actions = catalog.get("legal_action_templates", {}).get("resize_cell", [])
        fresh_actions = [action for action in resize_actions if action_key(action) not in failed_keys]
        if fresh_actions:
            selected_arc, selected_cone, selected_catalog = arc, cone, catalog
            break
        rejected_targets.append({"instance": instance, "reason": "all current-state resize candidates were already previewed with non-improving WNS"})
        # One global observe plus the current cone/catalog has already been counted.
        # The loop is further constrained by the overall observation budget.
        if controller["observation_calls"] + 2 > config["actions"]["max_observation_calls"]:
            break

    if selected_arc is None:
        status = "no_fresh_resize_candidate"
        action_mask = {"resize_cell": [], "insert_buffer": [], "stop": True}
        diagnosis: dict[str, Any] = {"reason": "No fresh current-state resize candidate among bounded top critical arcs.", "rejected_targets": rejected_targets}
        proposal = None
        neighborhood = []
    else:
        resize_actions = selected_catalog["legal_action_templates"]["resize_cell"]
        fresh_actions = [action for action in resize_actions if action_key(action) not in failed_keys]
        primary_path = next((path for path in selected_cone.get("local_max_path_summaries", []) if path.get("target_on_data_path")), {})
        through = primary_path.get("through_target", {})
        cell_delay = through.get("cell_arc_delay_ps")
        next_net_delay = through.get("next_net_delay_ps")
        output_net = through.get("output_point", {}).get("net")
        net_summary = selected_cone.get("connected_net_summaries", {}).get(output_net or "", {})
        loads = net_summary.get("load_count")
        ratio = (next_net_delay / cell_delay) if isinstance(cell_delay, (int, float)) and cell_delay > 0 and isinstance(next_net_delay, (int, float)) else None
        buffer_rationale = "not generated: buffer insertion requires a legal placement policy and a measured net-delay/fanout rationale"
        # This conservative mask intentionally does not manufacture a buffer
        # location. A later placement-policy tool can fill that field.
        action_mask = {"resize_cell": fresh_actions, "insert_buffer": [], "stop": True}
        proposal = fresh_actions[0] if fresh_actions else None
        status = "proposal_ready" if proposal else "no_fresh_resize_candidate"
        diagnosis = {
            "selected_instance": selected_arc["instance"],
            "selection_reason": "highest-ranked visible critical arc with a fresh current-ODB equivalent resize candidate within bounded top-6 exploration",
            "visible_global_arc": selected_arc,
            "local_delay_decomposition": {
                "cell_arc_delay_ps": cell_delay,
                "next_net_delay_ps": next_net_delay,
                "next_net_to_cell_ratio": round(ratio, 3) if ratio is not None else None,
                "output_net": output_net,
                "output_net_load_count": loads,
            },
            "buffer_policy": buffer_rationale,
        }
        neighborhood = extract_frontier(selected_cone)

    controller["proposals"] += 1
    # The count includes exactly one global observation plus the actual selected
    # cone/catalog pairs (or all bounded attempts). Skill/knowledge retrieval is
    # local file access and deliberately not charged as an OpenROAD observation.
    if controller["observation_calls"] == 0:
        controller["observation_calls"] = 1
    else:
        # The initial selected loop increments cone/catalog but not global observe.
        controller["observation_calls"] += 1
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    context = {
        "episode_id": episode_id,
        "operation": "propose",
        "status": status,
        "current_state": current,
        "budgets": {
            "openroad_observation_calls_used": controller["observation_calls"],
            "openroad_observation_calls_max": config["actions"]["max_observation_calls"],
            "preview_actions_max": config["actions"]["max_preview_actions"],
            "committed_actions_max": config["actions"]["max_committed_actions"],
        },
        "global_observation": {
            "qor": observation.get("qor"),
            "top_reg2reg_paths": observation.get("top_reg2reg_paths", [])[:5],
            "ranked_critical_cell_arcs": observation.get("ranked_critical_cell_arcs", [])[:6],
            "artifact": observation.get("raw_log"),
        },
        "verified_skills": verified_skills.get("skills", []),
        "reference_only_knowledge": reference_knowledge.get("knowledge", []),
        "reference_knowledge_guard": reference_knowledge.get("hard_guard"),
        "same_state_preview_history": current_previews[-8:],
        "excluded_action_keys": sorted(failed_keys),
        "diagnosis": diagnosis,
        "neighborhood_frontier": neighborhood,
        "action_mask": action_mask,
        "rule_policy_proposal": proposal,
        "required_next_step": "Run preview_action.py only with an action from action_mask against current_state; commit is prohibited until state-bound preview passes the commit gate.",
        "controller_contract": {
            "odb_modified": False,
            "preview_invoked": False,
            "commit_invoked": False,
            "automatic_repair_invoked": False,
        },
    }
    context_path = contexts_dir / f"propose-{timestamp}.json"
    context_path.write_text(json.dumps(context, indent=2), encoding="utf-8")
    controller["history"].append({"timestamp": timestamp, "context": relative(context_path), "status": status, "proposal": proposal})
    controller_path.write_text(json.dumps(controller, indent=2), encoding="utf-8")
    context["context_artifact"] = relative(context_path)
    return context


def main() -> None:
    parser = argparse.ArgumentParser(description="Read-only controller for state-bound ECO episode proposals.")
    sub = parser.add_subparsers(dest="operation", required=True)
    propose_parser = sub.add_parser("propose")
    propose_parser.add_argument("episode_id")
    args = parser.parse_args()
    try:
        result = propose(args.episode_id)
    except (FileNotFoundError, RuntimeError, ValueError, json.JSONDecodeError) as error:
        result = {"status": "error", "operation": args.operation, "episode_id": args.episode_id, "error": str(error)}
    print(json.dumps(result, indent=2))
    if result.get("status") == "error":
        raise SystemExit(2)


if __name__ == "__main__":
    main()
