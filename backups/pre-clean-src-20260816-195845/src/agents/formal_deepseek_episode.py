#!/usr/bin/env python3
"""Frozen-protocol DeepSeek ECO experiment runner (formal action-space group A).

This runner is distinct from development scripts. It never reads development preview
history as an action exclusion rule; only artifacts produced inside this formal
experiment affect its action mask. It enforces plan-first, <=2 inspections, then
preview/commit/reflect under the approved experiment protocol.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from runtime.case_runtime import load_case
from runtime.eco_runtime import ROOT, RUNS, action_key, append_event, call_json, dump, load, rel, state_from_manifest
from agents.deepseek_agent_episode import summary_catalog, summary_cluster, summary_cone, summary_global, topology_instances

PROTOCOL = ROOT / "formal_experiment_protocol.md"
CONTRACT = ROOT / "configs" / "agent_tool_contract.json"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def formal_history(events: Path, state_sha: str) -> list[dict[str, Any]]:
    history: list[dict[str, Any]] = []
    if not events.exists():
        return history
    for line in events.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        event = json.loads(line)
        preview = event.get("preview", {})
        if preview.get("state_sha") != state_sha:
            continue
        action = preview.get("action")
        if action:
            history.append(preview)
    return history


def protocol_hash() -> str:
    return sha256(PROTOCOL)


def counters(case: dict[str, Any], used: dict[str, int]) -> dict[str, int]:
    return {
        "observations_used": used["observations"], "observations_max": case["actions"]["max_observation_calls"],
        "previews_used": used["previews"], "previews_max": case["actions"]["max_preview_actions"],
        "commits_used": used["commits"], "commits_max": case["actions"]["max_committed_actions"],
    }


def system_context(state: dict[str, Any], observed: dict[str, Any], clustered: dict[str, Any], skills: dict[str, Any], knowledge: dict[str, Any], action_space: str) -> dict[str, Any]:
    system = summary_cluster(clustered)
    return {
        "protocol_version": "v1.0-draft", "state": state,
        "global_observation": summary_global(observed),
        "shared_endpoint_clusters": system.get("shared_endpoint_clusters", []),
        "primary_segment": system.get("dominant_topological_segments", [])[0] if system.get("dominant_topological_segments") else {},
        "system_boundary": system.get("system_boundary"),
        "verified_skills": [{"skill_id": s.get("skill_id"), "title": s.get("title"), "confidence": s.get("confidence"), "version": s.get("version")} for s in skills.get("skills", [])],
        "reference_knowledge": [{"knowledge_id": k.get("knowledge_id"), "title": k.get("title"), "status": k.get("status")} for k in knowledge.get("knowledge", [])],
        "reference_knowledge_guard": knowledge.get("hard_guard"),
        "constraints": {"hidden_derate_unavailable": True, "action_space": action_space, "max_information_targets": 2, "repair_automatic_forbidden": True},
    }


def policy_context(state: dict[str, Any], plan: dict[str, Any], inspected: dict[str, Any], options: list[dict[str, Any]], history: list[dict[str, Any]], budget: dict[str, int], skills: dict[str, Any], action_space: str) -> dict[str, Any]:
    return {
        "task": "Formal protocol experiment phase. Choose exactly one experiment or controller-authorized boundary stop.",
        "controller_phase": "experiment",
        "current_state": state,
        "approved_system_plan": plan,
        "inspected_targets": inspected,
        "same_formal_episode_history": history,
        "budget": budget,
        "verified_skills": [{"skill_id": s.get("skill_id"), "title": s.get("title"), "confidence": s.get("confidence"), "version": s.get("version")} for s in skills.get("skills", [])],
        "tool_mask": options,
        "stop_allowed": False,
        "controller_constraints": {"action_space": action_space, "no_more_target_inspection": True, "only_current_odb_candidates": True, "state_sha_gate": True, "automatic_repair_forbidden": True, "must_use_preview_before_commit": True},
    }


def run() -> dict[str, Any]:
    parser = argparse.ArgumentParser(description="Run a frozen-protocol DeepSeek ECO experiment.")
    parser.add_argument("episode_id")
    parser.add_argument("--model", default="deepseek-v4-flash")
    parser.add_argument("--max-experiments", type=int, default=4)
    parser.add_argument("--action-space", choices=["A", "L1-mixed"], default="A")
    args = parser.parse_args()
    case = load_case()
    episode_dir = RUNS / "formal_experiments" / args.episode_id
    events = episode_dir / "events.jsonl"
    artifacts = episode_dir / "artifacts"
    try:
        if episode_dir.exists():
            raise RuntimeError("formal episode id already exists; formal runs are immutable")
        # The verified commit tool owns a dedicated formal workspace under runs/episodes.
        # Formal artifacts live separately, but every preview and commit is bound to this
        # one immutable-snapshot chain so state path/SHA gates remain valid.
        work_id = f"formal_{args.episode_id}"
        call_json("commit_resize.py", ["init", work_id])
        work_dir = RUNS / "episodes" / work_id
        work_manifest_path = work_dir / "manifest.json"
        work_manifest = load(work_manifest_path)
        state = state_from_manifest(work_manifest)
        episode_dir.mkdir(parents=True, exist_ok=False)
        used = {"observations": 0, "previews": 0, "commits": 0}
        manifest = {"episode_id": args.episode_id, "workspace_episode_id": work_id, "workspace_manifest": rel(work_manifest_path), "protocol_sha256": protocol_hash(), "contract_sha256": sha256(CONTRACT), "action_space": args.action_space, "model": args.model, "initial_state": state, "events": rel(events), "development_history_excluded_from_action_mask": True, "created_at": datetime.now().isoformat()}
        dump(episode_dir / "manifest.json", manifest)

        # Phase 1: fixed system observation.
        observed = call_json("observe_dynamic.py", ["--state", state["path"]])
        clustered = call_json("inspect_system_cluster.py", ["--state", state["path"]])
        used["observations"] += 2
        skills = call_json("skill_memory.py", ["retrieve", "--case-id", case["case_id"], "--design", case["design"], "--platform", case["platform"], "--limit", "8"])
        knowledge = call_json("knowledge_memory.py", [])
        action_space_label = "A_resize_only" if args.action_space == "A" else "L1_independent_mixed_atomic"
        plan_ctx = system_context(state, observed, clustered, skills, knowledge, action_space_label)
        plan_ctx_path = artifacts / "system_plan_context.json"; dump(plan_ctx_path, plan_ctx)
        policy = call_json("deepseek_system_plan_policy.py", ["--context", rel(plan_ctx_path), "--model", args.model])
        plan = policy["system_plan"]
        dump(artifacts / "system_plan.json", {"plan": plan, "policy_artifact": policy.get("artifact"), "usage": policy.get("usage"), "context": rel(plan_ctx_path)})
        append_event(events, {"phase": "system_plan", "state": state, "observation": {"global": summary_global(observed), "cluster": summary_cluster(clustered)}, "policy": policy, "plan": plan})

        # Phase 2: exactly the plan's <=2 target inspections.
        inspected: dict[str, Any] = {}
        for item in plan["information_plan"]:
            if used["observations"] + 2 > case["actions"]["max_observation_calls"]:
                raise RuntimeError("formal protocol observation budget prevents planned inspection")
            instance = item["instance"]
            cone = call_json("inspect_local_cone_dynamic.py", ["--instance", instance, "--state", state["path"]])
            catalog = call_json("inspect_candidates_dynamic.py", ["--instance", instance, "--state", state["path"]])
            used["observations"] += 2
            inspected[instance] = {"why": item.get("why"), "cone": summary_cone(cone), "catalog": summary_catalog(catalog)}
            append_event(events, {"phase": "mechanism_inspection", "state": state, "instance": instance, "inspection": inspected[instance]})

        # Phase 3: only experiments. Development previews are deliberately ignored.
        for experiment_index in range(1, args.max_experiments + 1):
            hist = formal_history(events, state["sha256"])
            failed = {action_key(item["action"]) for item in hist if isinstance(item.get("delta_wns_ps"), (int, float)) and item["delta_wns_ps"] <= 0}
            options: list[dict[str, Any]] = []
            allowed_families = ("resize_cell",) if args.action_space == "A" else ("resize_cell", "remove_buffer")
            for instance, data in inspected.items():
                templates = data["catalog"].get("legal_action_templates", {})
                for family in allowed_families:
                    actions = templates.get(family, [])
                    if not isinstance(actions, list):
                        continue
                    for action in actions:
                        if action_key(action) in failed:
                            continue
                        purpose = "Formal group-A current-ODB equivalent resize preview." if family == "resize_cell" else "Formal L1 current-ODB explicit buffer-removal preview."
                        options.append({"id": f"preview:{len(options)}", "tool": "preview_action", "params": {"action": action}, "purpose": purpose})
            if not options:
                terminal = "action_space_insufficient"
                break
            budget = counters(case, used)
            decision_ctx = policy_context(state, plan, inspected, options, hist, budget, skills, action_space_label)
            decision_path = artifacts / f"experiment-{experiment_index:02d}-context.json"; dump(decision_path, decision_ctx)
            chosen_policy = call_json("deepseek_tool_policy.py", ["--context", rel(decision_path), "--model", args.model])
            decision = chosen_policy["decision"]
            chosen = next(item for item in options if item["id"] == decision["tool_id"])
            action = chosen["params"]["action"]
            action_path = artifacts / f"experiment-{experiment_index:02d}-action.json"; dump(action_path, action)
            preview = call_json("preview_action.py", ["--state", state["path"], "--action", rel(action_path)])
            used["previews"] += 1
            preview_ref = rel(RUNS / preview["run_id"] / "preview.json")
            outcome = {"state_sha": state["sha256"], "preview": preview_ref, "action": action, "physical_legal": preview.get("physical_checks", {}).get("check_placement_legal"), "delta_wns_ps": preview.get("delta_wns_ps"), "delta_tns_ps": preview.get("delta_tns_ps")}
            decision_label = "rejected_by_preview"
            if outcome["physical_legal"] and isinstance(outcome["delta_wns_ps"], (int, float)) and isinstance(outcome["delta_tns_ps"], (int, float)) and outcome["delta_wns_ps"] > 0 and outcome["delta_tns_ps"] >= 0:
                # Formal group A accepts the existing state-bound commit gate.
                commit = call_json("commit_resize.py", ["commit", work_id, preview_ref])
                used["commits"] += 1
                outcome["commit"] = commit
                if commit.get("status") == "ok":
                    state = state_from_manifest(load(work_manifest_path))
                    decision_label = "committed"
            append_event(events, {"phase": "experiment", "index": experiment_index, "state": state, "context": rel(decision_path), "policy": chosen_policy, "chosen": chosen, "preview": outcome, "decision": decision_label})
            if used["previews"] >= case["actions"]["max_preview_actions"]:
                terminal = "preview_budget_exhausted"; break
        else:
            terminal = "formal_experiment_limit"

        ppa = call_json("measure_ppa.py", ["--state", state["path"]])
        append_event(events, {"phase": "final_ppa", "state": state, "ppa": ppa})
        result = {"status": "ok", "operation": "formal_deepseek_episode", "episode_id": args.episode_id, "protocol_sha256": protocol_hash(), "action_space": args.action_space, "model": args.model, "terminal_label": terminal, "current_state": state, "budget": counters(case, used), "artifacts": {"manifest": rel(episode_dir / "manifest.json"), "workspace_manifest": rel(work_manifest_path), "system_plan": rel(artifacts / "system_plan.json"), "events": rel(events)}, "contracts": {"development_history_excluded_from_action_mask": True, "reference_odb_modified": False, "automatic_repair_invoked": False, "hidden_derate_exposed_to_agent": False}}
    except Exception as error:
        result = {"status": "error", "operation": "formal_deepseek_episode", "episode_id": args.episode_id, "error": str(error)}
    print(json.dumps(result, indent=2, ensure_ascii=False))
    if result["status"] == "error":
        raise SystemExit(2)


if __name__ == "__main__":
    run()
