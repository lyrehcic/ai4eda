#!/usr/bin/env python3
"""One-command, multi-round, tool-masked DeepSeek ECO agent episode.

DeepSeek chooses the next *declared* operation from a controller-built mask.
The controller owns current-state binding, candidate validation, tool execution,
budgets, physical checks, commit gates, skill updates and audit artifacts.
"""
from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Any

from runtime.eco_runtime import ROOT, RUNS, action_key, active_case, append_event, call_json, compact_skill, dump, episode_state_preview_history, load, rel, state_from_manifest

CONTRACT = ROOT / "configs" / "agent_tool_contract.json"
GENERIC_RESIZE_SKILL = "ECO-EQUIV-RESIZE-NONMONOTONIC-002"
GENERIC_BUFFER_SKILL = "ECO-EXPLICIT-BUFFER-TOPOLOGY-001"


def state_budget(case: dict[str, Any], counters: dict[str, int]) -> dict[str, int]:
    return {
        "observations_used": counters["observations_used"],
        "observations_max": case["actions"]["max_observation_calls"],
        "previews_used": counters["previews_used"],
        "previews_max": case["actions"]["max_preview_actions"],
        "commits_used": counters["commits_used"],
        "commits_max": case["actions"]["max_committed_actions"],
    }


def summary_global(payload: dict[str, Any]) -> dict[str, Any]:
    return {"qor": payload.get("qor"), "top_paths": payload.get("top_reg2reg_paths", [])[:5], "ranked_cell_arcs": payload.get("ranked_critical_cell_arcs", [])[:10], "artifact": payload.get("raw_log")}


def summary_cluster(payload: dict[str, Any]) -> dict[str, Any]:
    system = payload.get("system_cluster", {})
    return {"unique_failing_paths": system.get("unique_failing_paths"), "shared_endpoint_clusters": system.get("shared_endpoint_clusters", [])[:2], "dominant_topological_segments": system.get("dominant_topological_segments", [])[:2], "system_boundary": system.get("system_boundary"), "artifact": payload.get("raw_log")}


def summary_cone(payload: dict[str, Any]) -> dict[str, Any]:
    return {"target_instance": payload.get("target_instance"), "instance": payload.get("instance"), "local_max_path_summaries": payload.get("local_max_path_summaries", [])[:3], "connected_net_summaries": payload.get("connected_net_summaries", {}), "artifact": payload.get("raw_log")}


def summary_catalog(payload: dict[str, Any]) -> dict[str, Any]:
    return {"instance": payload.get("instance"), "equivalent_cells": payload.get("equivalent_cells", []), "filtered_buffers": payload.get("filtered_buffers", []), "buffer_library_options": payload.get("buffer_library_options", []), "legal_action_templates": payload.get("legal_action_templates", {}), "artifact": payload.get("raw_log")}


def action_purpose(action: dict[str, Any]) -> str:
    if action.get("type") == "remove_buffer":
        return "Test explicit removal of this visible current-state buffer in a temporary placement-RC session; the controller will require exactly one native buffer removal, legal placement and a positive QoR delta before commit."
    if action.get("type") == "insert_buffer":
        return "Test this exact controller-catalogued branch buffer insertion in a temporary placement-RC session."
    return "Test this exact current-state resize action in a temporary legalized session."


def failed_preview_reflection(action: dict[str, Any], legal: bool, wns: Any, tns: Any) -> tuple[str, str]:
    if action.get("type") == "resize_cell":
        return GENERIC_RESIZE_SKILL, f"Agent previewed resize {action.get('instance')} to {action.get('target_master')} on current state; legal={legal}, ΔWNS={wns}, ΔTNS={tns}. This refutes only this state-bound resize hypothesis."
    return GENERIC_BUFFER_SKILL, f"Agent previewed explicit topology action {action.get('type')} on current state; legal={legal}, ΔWNS={wns}, ΔTNS={tns}. This refutes only this exact state-bound buffer hypothesis."


def topology_instances(memory: dict[str, Any]) -> list[str]:
    """Return true instance order from the worst visible continuous segment."""
    segments = memory.get("cluster", {}).get("dominant_topological_segments", [])
    if not segments:
        return []
    return [m["instance"] for m in segments[0].get("members", []) if m.get("instance")]


def current_cluster_instances(memory: dict[str, Any], history: list[dict[str, Any]]) -> list[str]:
    """Prioritize untried nodes adjacent to previously tested segment actions.

    This is not a hidden-root-cause heuristic: it uses only visible segment
    topology and the public state-bound action history. It makes the Stage-A
    target shortlist meaningful for system-sequence experiments.
    """
    ordered = topology_instances(memory)
    if not ordered:
        return []
    tried = {item.get("action", {}).get("instance") for item in history}
    indexed = {name: index for index, name in enumerate(ordered)}
    untried = [name for name in ordered if name not in tried]
    def score(name: str) -> tuple[int, int]:
        i = indexed[name]
        adjacent_tried = sum(1 for j in (i - 1, i + 1) if 0 <= j < len(ordered) and ordered[j] in tried)
        return (adjacent_tried, -i)
    # First inspect untried nodes bordering known experiments; retain the rest
    # in topology order as a fallback when no such frontier exists.
    return sorted(untried, key=score, reverse=True) + [name for name in ordered if name in tried]


def visible_downstream_remove_actions(cone: dict[str, Any], catalog: dict[str, Any]) -> list[dict[str, str]]:
    """Derive safe removal candidates from agent-visible current-state evidence.

    The inspected logic cell need not be a buffer itself.  A local timing cone
    may visibly report a downstream buffer on the timing path; when that cell's
    master is also in the current ODB's filtered removable-buffer catalog, it is
    a legal *candidate for preview*.  This bridge exposes no oracle metadata,
    placements, construction history, or precomputed answer.
    """
    removable_masters = {
        item.get("master")
        for item in catalog.get("filtered_buffers", [])
        if isinstance(item, dict) and isinstance(item.get("master"), str)
    }
    candidates: list[dict[str, str]] = []
    seen: set[str] = set()
    for path in cone.get("local_max_path_summaries", []):
        downstream = path.get("through_target", {}).get("immediate_downstream", {})
        instance, master = downstream.get("instance"), downstream.get("cell")
        if not isinstance(instance, str) or not isinstance(master, str):
            continue
        if master not in removable_masters or instance in seen:
            continue
        seen.add(instance)
        candidates.append({"type": "remove_buffer", "instance": instance})
    return candidates


def tool_mask(state: dict[str, Any], memory: dict[str, Any], history: list[dict[str, Any]], budget: dict[str, int]) -> list[dict[str, Any]]:
    mask: list[dict[str, Any]] = []
    if budget["observations_used"] + 2 <= budget["observations_max"] and ("global" not in memory or "cluster" not in memory):
        mask.append({"id": "observe_system", "tool": "observe_system", "params": {}, "purpose": "Obtain current WNS/TNS, visible critical paths and a shared system-cluster hypothesis together."})
    instances = current_cluster_instances(memory, history)
    inspected = memory.get("cones", {})
    cataloged = memory.get("catalogs", {})
    # Stage A has a strict information budget: after the system snapshot, the
    # model may inspect at most two *previously untried* cluster members. This
    # prevents an LLM from spending the entire episode scanning a ranked list.
    prior_instances = {item.get("action", {}).get("instance") for item in history}
    inspected_count = len({item for item in instances if item in inspected or item in cataloged})
    if inspected_count < 2:
        untried = [item for item in instances if item not in prior_instances]
        ordered_targets = untried + [item for item in instances if item not in untried]
        for instance in ordered_targets:
            if budget["observations_used"] + 2 > budget["observations_max"]:
                break
            if instance not in inspected or instance not in cataloged:
                mask.append({"id": f"inspect_target:{instance}", "tool": "inspect_target", "params": {"instance": instance}, "purpose": "Stage-A mechanism evidence: inspect this previously untried cluster member's local cell/net mechanism, neighborhood, and current-ODB candidates."})
                if len([m for m in mask if m["tool"] == "inspect_target"]) >= 2 - inspected_count:
                    break
    failed = {item["action_key"] for item in history if item.get("status") == "ok" and isinstance(item.get("delta_wns_ps"), (int, float)) and item["delta_wns_ps"] <= 0}
    available: list[dict[str, Any]] = []
    for instance in instances:
        if instance not in inspected or instance not in cataloged:
            continue
        templates = cataloged[instance].get("legal_action_templates", {})
        # Downstream buffers can be visible in the inspected timing cone even
        # when the inspected root is a logic cell. Expose those state-bound
        # removal candidates before resize alternatives, but still require the
        # same preview/commit physical and QoR gates as every other action.
        visible_removals = visible_downstream_remove_actions(inspected[instance], cataloged[instance])
        candidate_families = [
            ("remove_buffer", visible_removals + templates.get("remove_buffer", [])),
            ("resize_cell", templates.get("resize_cell", [])),
            ("insert_buffer", templates.get("insert_buffer", [])),
        ]
        for family, family_actions in candidate_families:
            if not isinstance(family_actions, list):
                continue
            for action in family_actions:
                if action_key(action) in failed:
                    continue
                entry = {"action": action, "cone": inspected[instance]}
                available.append(entry)
                if budget["previews_used"] < budget["previews_max"]:
                    mask.append({"id": f"preview:{len(available)-1}", "tool": "preview_action", "params": {"action": action}, "purpose": action_purpose(action)})
    # Only generate two-action sequences for adjacent members already inspected
    # and catalogued; history does not authorize bypassing individual action masks.
    ordered = [item for item in topology_instances(memory) if item in inspected and item in cataloged]
    if budget["previews_used"] < budget["previews_max"]:
        for left, right in zip(ordered, ordered[1:]):
            la = cataloged[left].get("legal_action_templates", {}).get("resize_cell", [])
            ra = cataloged[right].get("legal_action_templates", {}).get("resize_cell", [])
            if not la or not ra:
                continue
            actions = [la[0], ra[0]]
            if any(action_key(action) in failed for action in actions):
                continue
            mask.append({"id": f"sequence:{left}:{right}", "tool": "preview_resize_sequence", "params": {"actions": actions}, "purpose": "Test a topology-ordered two-resize system hypothesis in a temporary session; it cannot commit directly."})
            break
    positive = [item for item in memory.get("positive_previews", []) if item.get("state_sha") == state["sha256"]]
    for item in positive:
        if budget["commits_used"] < budget["commits_max"]:
            mask.append({"id": f"commit:{item['preview']}", "tool": "commit_action", "params": {"preview": item["preview"]}, "purpose": "Commit a current-state, legal, positive preview through the immutable snapshot gate."})
    if "ppa" not in memory:
        mask.append({"id": "measure_ppa", "tool": "measure_ppa", "params": {}, "purpose": "Measure current timing, area, utilization and vectorless power for audit."})
    return mask


def make_context(state: dict[str, Any], memory: dict[str, Any], budget: dict[str, int], mask: list[dict[str, Any]], skills: dict[str, Any], knowledge: dict[str, Any], history: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "task": "System-level JPEG/ASAP7 post-route ECO. Select one next declared operation or stop.",
        "current_state": state,
        "budget": budget,
        "visible_evidence": memory,
        "same_state_preview_history": history[-12:],
        "verified_skills": [compact_skill(card) for card in skills.get("skills", [])],
        "reference_knowledge": [{"knowledge_id": k.get("knowledge_id"), "title": k.get("title"), "status": k.get("status")} for k in knowledge.get("knowledge", [])],
        "reference_knowledge_guard": knowledge.get("hard_guard"),
        "controller_phase": "system_observation" if "cluster" not in memory else ("mechanism_exploration" if len(memory.get("cones", {})) < 2 else "experiment_required"),
        "tool_mask": mask,
        "stop_allowed": False,
        "controller_constraints": {"one_tool_call_per_round": True, "reference_odb_immutable": True, "automatic_repair_forbidden": True, "sequence_preview_temporary_only": True, "hidden_derate_unavailable": True, "stop_requires_controller_authorization": True},
    }


def execute(choice: dict[str, Any], state: dict[str, Any], memory: dict[str, Any], counters: dict[str, int], episode: str) -> tuple[dict[str, Any], dict[str, Any] | None]:
    tool, params = choice["tool"], choice["params"]
    if tool == "observe_system":
        observed = call_json("observe_dynamic.py", ["--state", state["path"]])
        clustered = call_json("inspect_system_cluster.py", ["--state", state["path"]])
        counters["observations_used"] += 2
        memory["global"] = summary_global(observed)
        memory["cluster"] = summary_cluster(clustered)
        return {"tool": tool, "result": {"global": memory["global"], "cluster": memory["cluster"]}}, None
    if tool == "inspect_target":
        inst = params["instance"]
        cone = call_json("inspect_local_cone_dynamic.py", ["--instance", inst, "--state", state["path"]])
        catalog = call_json("inspect_candidates_dynamic.py", ["--instance", inst, "--state", state["path"]])
        counters["observations_used"] += 2
        memory.setdefault("cones", {})[inst] = summary_cone(cone)
        memory.setdefault("catalogs", {})[inst] = summary_catalog(catalog)
        return {"tool": tool, "instance": inst, "result": {"cone": memory["cones"][inst], "catalog": memory["catalogs"][inst]}}, None
    if tool == "measure_ppa":
        payload = call_json("measure_ppa.py", ["--state", state["path"]]); memory["ppa"] = payload; return {"tool": tool, "result": payload}, None
    if tool == "preview_action":
        action = params["action"]; action_path = ROOT / "runs" / "episodes" / episode / "agent_actions" / f"action-{datetime.now().strftime('%Y%m%d-%H%M%S')}.json"; dump(action_path, action)
        payload = call_json("preview_action.py", ["--state", state["path"], "--action", rel(action_path)]); counters["previews_used"] += 1
        preview = rel(RUNS / payload["run_id"] / "preview.json")
        legal = payload.get("physical_checks", {}).get("check_placement_legal") is True; wns, tns = payload.get("delta_wns_ps"), payload.get("delta_tns_ps")
        result = {"tool": tool, "action": action, "preview": preview, "physical_legal": legal, "delta_wns_ps": wns, "delta_tns_ps": tns}
        if legal and isinstance(wns, (int, float)) and isinstance(tns, (int, float)) and wns > 0 and tns >= 0:
            memory.setdefault("positive_previews", []).append({"preview": preview, "state_sha": state["sha256"], "action": action})
        else:
            skill_id, reflection = failed_preview_reflection(action, legal, wns, tns)
            skill = call_json("skill_memory.py", ["add-preview", "--skill", skill_id, "--preview", preview, "--relation", "supports", "--reflection", reflection])
            result["skill_update"] = skill
        return result, None
    if tool == "preview_resize_sequence":
        seq_path = ROOT / "runs" / "episodes" / episode / "agent_actions" / f"sequence-{datetime.now().strftime('%Y%m%d-%H%M%S')}.json"; dump(seq_path, {"type": "resize_sequence", "actions": params["actions"]})
        payload = call_json("preview_sequence.py", ["--state", state["path"], "--sequence", rel(seq_path)]); counters["previews_used"] += 1
        return {"tool": tool, "actions": params["actions"], "preview": rel(RUNS / payload["run_id"] / "preview.json"), "result": payload}, None
    if tool == "commit_action":
        payload = call_json("commit_resize.py", ["commit", episode, params["preview"]]); counters["commits_used"] += 1
        if payload.get("status") == "ok":
            manifest = load(RUNS / "episodes" / episode / "manifest.json"); return {"tool": tool, "result": payload}, state_from_manifest(manifest)
        return {"tool": tool, "result": payload}, None
    raise RuntimeError(f"unsupported controller tool {tool}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Run an auditable, multi-round DeepSeek ECO agent episode.")
    parser.add_argument("episode_id")
    parser.add_argument("--model", default="deepseek-v4-flash")
    parser.add_argument("--max-rounds", type=int, default=28)
    args = parser.parse_args()
    case = active_case()
    episode_dir = RUNS / "episodes" / args.episode_id
    try:
        if not (episode_dir / "manifest.json").exists(): call_json("commit_resize.py", ["init", args.episode_id])
        manifest = load(episode_dir / "manifest.json"); state = state_from_manifest(manifest)
        trajectory = episode_dir / "llm_agent_trajectory"; events = trajectory / "events.jsonl"; runner = trajectory / "runner_state.json"
        counters = load(runner) if runner.exists() else {"round": 0, "observations_used": 0, "previews_used": 0, "commits_used": 0}
        memory: dict[str, Any] = {"cones": {}, "catalogs": {}, "positive_previews": []}
        # Each newly committed state must be re-observed; the current run starts clean.
        terminal = "round_limit"
        for _ in range(args.max_rounds):
            budget = state_budget(case, counters)
            if budget["observations_used"] >= budget["observations_max"] and budget["previews_used"] >= budget["previews_max"]:
                terminal = "all_budgets_exhausted"; break
            skills = call_json("skill_memory.py", ["retrieve", "--case-id", case["case_id"], "--design", case["design"], "--platform", case["platform"], "--limit", "8"])
            knowledge = call_json("knowledge_memory.py", [])
            history = episode_state_preview_history(events, state["sha256"])
            mask = tool_mask(state, memory, history, budget)
            if not mask:
                terminal = "no_legal_tool_remaining"; break
            counters["round"] += 1
            context = make_context(state, memory, budget, mask, skills, knowledge, history)
            ctx_path = trajectory / "contexts" / f"round-{counters['round']:03d}.json"; dump(ctx_path, context)
            policy = call_json("deepseek_tool_policy.py", ["--context", rel(ctx_path), "--model", args.model])
            decision = policy["decision"]
            if decision["tool_id"] == "stop":
                # Normal runs do not expose stop while legal exploration remains.
                append_event(events, {"round": counters["round"], "state": state, "context": rel(ctx_path), "policy": policy, "decision": decision, "execution": None, "terminal": True}); terminal = "controller_authorized_model_stop"; break
            chosen = next(item for item in mask if item["id"] == decision["tool_id"])
            execution, new_state = execute(chosen, state, memory, counters, args.episode_id)
            append_event(events, {"round": counters["round"], "state_before": state, "context": rel(ctx_path), "policy_artifact": policy.get("decision_artifact"), "usage": policy.get("usage"), "decision": decision, "chosen_tool": chosen, "execution": execution})
            if new_state is not None:
                state = new_state; memory = {"cones": {}, "catalogs": {}, "positive_previews": []}
            dump(runner, counters)
        learning: dict[str, Any] = {"status": "not_attempted", "reason": "no accepted commits"}
        if counters["commits_used"] > 0:
            try:
                learning = call_json("learn_from_episode.py", ["--episode", args.episode_id])
            except Exception as error:
                learning = {"status": "writeback_error", "error": str(error)}
        result = {"status": "ok", "operation": "deepseek_multi_round_episode", "episode_id": args.episode_id, "model": args.model, "terminal_reason": terminal, "current_state": state, "budget": state_budget(case, counters), "trajectory": {"events": rel(events), "runner_state": rel(runner)}, "learning": learning, "contracts": {"only_masked_tools": True, "reference_odb_modified": False, "automatic_repair_invoked": False, "hidden_derate_exposed_to_agent": False}}
    except Exception as error:
        result = {"status": "error", "episode_id": args.episode_id, "error": str(error)}
    print(json.dumps(result, indent=2, ensure_ascii=False))
    if result["status"] == "error": raise SystemExit(2)

if __name__ == "__main__": main()
