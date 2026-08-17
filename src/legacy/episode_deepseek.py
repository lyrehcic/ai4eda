#!/usr/bin/env python3
"""One-step DeepSeek-controlled ECO episode.

The controller, not the model, constructs state observations, action masks,
budgets and all execution gates. DeepSeek can select one current-mask action
for preview or STOP. This script is intentionally one step per invocation for
first API validation; multi-step orchestration is enabled only after its output
schema and audit trail are verified.
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Any

from episode_auto import CONFIG, ROOT, RUNS, append_event, call_json, dump, load, rel, state_from_manifest
from episode_frontier import expand_one, initial_state_context


def make_context(
    episode_id: str,
    state: dict[str, Any],
    context: dict[str, Any],
    proposals: list[dict[str, Any]],
    budget: dict[str, int],
) -> dict[str, Any]:
    mask = []
    for index, proposal in enumerate(proposals):
        action = proposal["action"]
        diag = proposal["diagnosis"]
        mask.append(
            {
                "action_id": f"a{index}",
                "action": action,
                "mechanism_evidence": {
                    "target": diag.get("target"),
                    "local_cell_arc_delay_ps": diag.get("local_cell_arc_delay_ps"),
                    "immediate_next_net_delay_ps": diag.get("immediate_next_net_delay_ps"),
                    "next_net_to_cell_ratio": diag.get("next_net_to_cell_ratio"),
                    "output_net_load_count": diag.get("output_net_load_count"),
                    "origin": proposal["node"].get("origin"),
                    "neighborhood_frontier": diag.get("neighborhood_frontier", [])[:4],
                },
            }
        )
    return {
        "task": "Choose exactly one allowed ECO preview action or stop.",
        "episode_id": episode_id,
        "current_state": state,
        "budgets": budget,
        "global_observation": context["global"],
        "prior_same_state_previews": context.get("prior_previews_same_state", []),
        "verified_skills": context.get("verified_skills", []),
        "reference_knowledge": context.get("reference_knowledge", []),
        "reference_knowledge_guard": context.get("reference_knowledge_guard"),
        "action_mask": mask,
        "hard_constraints": [
            "Select only an action_id in action_mask, or stop.",
            "Never invent a cell, net, pin or buffer location.",
            "Never request hidden derate information.",
            "Preview is not commit; local tool gates decide commit separately.",
        ],
    }


def run_once(episode_id: str, model: str) -> dict[str, Any]:
    case = load(CONFIG)
    ep = RUNS / "episodes" / episode_id
    manifest_path = ep / "manifest.json"
    if not manifest_path.exists():
        call_json("commit_resize.py", ["init", episode_id])
    manifest = load(manifest_path)
    state = state_from_manifest(manifest)
    trajectory = ep / "deepseek_trajectory"
    events_path = trajectory / "events.jsonl"
    runner_path = trajectory / "runner_state.json"
    runner = load(runner_path) if runner_path.exists() else {"observations_used": 0, "previews_used": 0, "commits_used": 0, "step": 0}
    budget = {
        "observations_used": int(runner["observations_used"]),
        "observations_max": case["actions"]["max_observation_calls"],
        "previews_used": int(runner["previews_used"]),
        "previews_max": case["actions"]["max_preview_actions"],
        "commits_used": int(runner["commits_used"]),
        "commits_max": case["actions"]["max_committed_actions"],
    }
    # Global observation plus up to three frontier-derived options. The controller
    # owns all tool calls and does not send raw logs or hidden files to DeepSeek.
    context = initial_state_context(state, budget, case, [])
    proposals: list[dict[str, Any]] = []
    while len(proposals) < 3 and budget["observations_used"] + 2 <= budget["observations_max"]:
        proposal = expand_one(context, budget)
        if proposal is None:
            break
        proposals.append(proposal)
    if not proposals:
        return {"status": "no_action", "episode_id": episode_id, "reason": "controller found no fresh legal resize candidate", "budgets": budget}
    llm_context = make_context(episode_id, state, context, proposals, budget)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    context_path = trajectory / "contexts" / f"step-{runner['step'] + 1:03d}-{stamp}.json"
    dump(context_path, llm_context)
    policy = call_json("deepseek_policy.py", ["--context", rel(context_path), "--model", model])
    decision = policy["decision"]
    runner["step"] += 1
    step = runner["step"]
    if decision["decision"] == "stop":
        event = {
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "step": step,
            "state_before": state,
            "policy": "deepseek_action_masked",
            "context_artifact": rel(context_path),
            "policy_artifact": policy.get("decision_artifact"),
            "policy_decision": decision,
            "decision": "model_stop",
            "contract": policy.get("policy_contract"),
        }
        append_event(events_path, event)
        dump(runner_path, runner)
        return {"status": "ok", "episode_id": episode_id, "step": step, "decision": "model_stop", "trajectory_event": rel(events_path), "budgets": budget}
    chosen = next(item for item in llm_context["action_mask"] if item["action_id"] == decision["action_id"])
    action = chosen["action"]
    action_path = trajectory / "actions" / f"step-{step:03d}.json"
    dump(action_path, action)
    preview = call_json("preview_action.py", ["--state", state["path"], "--action", rel(action_path)])
    budget["previews_used"] += 1
    preview_path = RUNS / preview["run_id"] / "preview.json"
    wns, tns = preview.get("delta_wns_ps"), preview.get("delta_tns_ps")
    legal = preview.get("physical_checks", {}).get("check_placement_legal") is True
    accepted = legal and isinstance(wns, (float, int)) and isinstance(tns, (float, int)) and wns > 0 and tns >= 0
    commit = None
    skill_update = None
    reflection = None
    if accepted and budget["commits_used"] < budget["commits_max"]:
        commit = call_json("commit_resize.py", ["commit", episode_id, rel(preview_path)])
        budget["commits_used"] += 1
        outcome_decision = "committed" if commit.get("status") == "ok" else "commit_rejected"
    else:
        outcome_decision = "rejected_by_preview"
        if legal and action.get("type") == "resize_cell":
            reflection = (
                f"DeepSeek selected {action['instance']} to {action['target_master']} using current-state evidence. "
                f"The legal preview changed WNS by {wns:.2f} ps and TNS by {tns:.2f} ps; this result updates the state-bound resize hypothesis."
            )
            skill_update = call_json(
                "skill_memory.py",
                ["add-preview", "--skill", "ECO-RESIZE-NONMONOTONIC-001", "--preview", rel(preview_path), "--relation", "supports", "--reflection", reflection],
            )
    event = {
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "step": step,
        "state_before": state,
        "policy": "deepseek_action_masked",
        "model": policy.get("model"),
        "context_artifact": rel(context_path),
        "policy_artifact": policy.get("decision_artifact"),
        "policy_decision": decision,
        "action": action,
        "action_artifact": rel(action_path),
        "mechanism_evidence": chosen["mechanism_evidence"],
        "preview_artifact": rel(preview_path),
        "outcome": {"physical_legal": legal, "delta_wns_ps": wns, "delta_tns_ps": tns, "fidelity_note": preview.get("fidelity_note")},
        "decision": outcome_decision,
        "reflection": reflection,
        "skill_update": skill_update,
        "commit": commit,
        "contract": policy.get("policy_contract"),
    }
    append_event(events_path, event)
    runner.update({"observations_used": budget["observations_used"], "previews_used": budget["previews_used"], "commits_used": budget["commits_used"]})
    dump(runner_path, runner)
    return {
        "status": "ok",
        "episode_id": episode_id,
        "step": step,
        "model": policy.get("model"),
        "policy_decision": decision,
        "outcome_decision": outcome_decision,
        "current_state": commit.get("current_state") if commit else state,
        "budgets": budget,
        "trajectory_event": rel(events_path),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run one action-masked DeepSeek ECO decision and gated preview.")
    parser.add_argument("episode_id")
    parser.add_argument("--model", default="deepseek-v4-flash")
    args = parser.parse_args()
    try:
        result = run_once(args.episode_id, args.model)
    except (RuntimeError, ValueError, FileNotFoundError, json.JSONDecodeError, StopIteration) as error:
        result = {"status": "error", "episode_id": args.episode_id, "error": str(error)}
    print(json.dumps(result, indent=2, ensure_ascii=False))
    if result["status"] == "error":
        raise SystemExit(2)


if __name__ == "__main__":
    main()
