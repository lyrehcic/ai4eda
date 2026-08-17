#!/usr/bin/env python3
"""Lazy-frontier ECO rule-policy baseline.

Compared with episode_auto.py, this runner does not eagerly inspect every top
critical arc.  It observes a state once, expands one agenda node at a time, and
adds immediate upstream/downstream/shared-load hypotheses only after receiving
real preview feedback.  After a committed action, the child state's agenda is
seeded with the accepted action's immediate neighbors to test sequential local
synergy under a new state SHA-256.
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Any

from episode_auto import (
    CONFIG,
    ROOT,
    RUNS,
    action_key,
    all_state_preview_history,
    append_event,
    call_json,
    compact_skill,
    diagnosis_from,
    dump,
    load,
    rel,
    render_report,
    state_from_manifest,
)


def compact_global(observation: dict[str, Any]) -> dict[str, Any]:
    return {
        "qor": observation.get("qor"),
        "top_reg2reg_paths": observation.get("top_reg2reg_paths", [])[:5],
        "ranked_critical_cell_arcs": observation.get("ranked_critical_cell_arcs", [])[:8],
        "raw_log": observation.get("raw_log"),
    }


def initial_state_context(state: dict[str, Any], budget: dict[str, int], case: dict[str, Any], parent_focus: list[dict[str, str]]) -> dict[str, Any]:
    if budget["observations_used"] + 1 > budget["observations_max"]:
        raise RuntimeError("observation budget exhausted before state observation")
    observe = call_json("observe_dynamic.py", ["--state", state["path"]])
    budget["observations_used"] += 1
    skills = call_json(
        "skill_memory.py",
        ["retrieve", "--case-id", case["case_id"], "--design", case["design"], "--platform", case["platform"], "--limit", "6"],
    )
    knowledge = call_json("knowledge_memory.py", [])
    rank_map = {arc.get("instance"): arc for arc in observe.get("ranked_critical_cell_arcs", [])[:8] if arc.get("instance")}
    agenda: list[dict[str, Any]] = []
    seen: set[str] = set()
    # A committed prior action is the strongest local hypothesis for the child
    # state: examine its direct timing neighbors before restarting global scan.
    for focus in parent_focus:
        instance = focus.get("instance")
        if instance and instance not in seen:
            agenda.append({"instance": instance, "priority": 1000, "origin": f"accepted_action_{focus.get('relation', 'neighbor')}", "arc": rank_map.get(instance)})
            seen.add(instance)
    for position, arc in enumerate(observe.get("ranked_critical_cell_arcs", [])[:8]):
        instance = arc.get("instance")
        if instance and instance not in seen:
            agenda.append({"instance": instance, "priority": 500 - position, "origin": "global_ranked_critical_arc", "arc": arc})
            seen.add(instance)
    return {
        "state": state,
        "global": compact_global(observe),
        "verified_skills": [compact_skill(skill) for skill in skills.get("skills", [])],
        "reference_knowledge": [{"knowledge_id": item.get("knowledge_id"), "title": item.get("title")} for item in knowledge.get("knowledge", [])],
        "reference_knowledge_guard": knowledge.get("hard_guard"),
        "agenda": agenda,
        "expanded": [],
        "parent_focus": parent_focus,
    }


def failures_for_state(sha: str) -> tuple[list[dict[str, Any]], set[str]]:
    history = all_state_preview_history(sha)
    failures = {
        item["action_key"]
        for item in history
        if item.get("status") == "ok" and isinstance(item.get("delta_wns_ps"), (int, float)) and item["delta_wns_ps"] <= 0
    }
    return history, failures


def expand_one(context: dict[str, Any], budget: dict[str, int]) -> dict[str, Any] | None:
    """Expand exactly one agenda node. Returns a fresh resize proposal if found."""
    state = context["state"]
    history, failed = failures_for_state(state["sha256"])
    context["prior_previews_same_state"] = history
    while context["agenda"]:
        node = context["agenda"].pop(0)
        instance = node["instance"]
        if instance in context["expanded"]:
            continue
        if budget["observations_used"] + 2 > budget["observations_max"]:
            context.setdefault("deferred", []).append({"instance": instance, "reason": "observation_budget_insufficient_for_cone_and_catalog"})
            return None
        cone = call_json("inspect_local_cone_dynamic.py", ["--instance", instance, "--state", state["path"]])
        catalog = call_json("inspect_candidates_dynamic.py", ["--instance", instance, "--state", state["path"]])
        budget["observations_used"] += 2
        context["expanded"].append(instance)
        diagnosis = diagnosis_from(cone, node.get("arc") or {"instance": instance})
        actions = [
            action for action in catalog.get("legal_action_templates", {}).get("resize_cell", [])
            if action_key(action) not in failed
        ]
        # Local expansion is only created after seeing real evidence for this
        # node. It is deliberately bounded to upstream/downstream plus two
        # shared loads to protect observation/token budgets.
        for neighbor in diagnosis.get("neighborhood_frontier", [])[:4]:
            related = neighbor.get("instance")
            if related and related not in context["expanded"] and not any(item["instance"] == related for item in context["agenda"]):
                relation = neighbor.get("relation", "neighbor")
                priority = 900 if relation in {"immediate_upstream", "immediate_downstream"} else 800
                context["agenda"].append({"instance": related, "priority": priority, "origin": f"frontier_from_{instance}_{relation}", "arc": None})
        context["agenda"].sort(key=lambda item: -item["priority"])
        context.setdefault("expansion_log", []).append(
            {
                "instance": instance,
                "origin": node["origin"],
                "diagnosis": diagnosis,
                "fresh_resize_action_count": len(actions),
                "cone_artifact": cone.get("raw_log"),
                "catalog_artifact": catalog.get("raw_log"),
            }
        )
        if actions:
            return {"action": actions[0], "diagnosis": diagnosis, "node": node, "context": context}
        context.setdefault("pruned", []).append({"instance": instance, "reason": "no fresh current-state resize candidate"})
    return None


def focus_from_commit(commit: dict[str, Any], event: dict[str, Any]) -> list[dict[str, str]]:
    if commit.get("status") != "ok":
        return []
    frontier = event.get("rationale", {}).get("diagnosis", {}).get("neighborhood_frontier", [])
    direct = [item for item in frontier if item.get("relation") in {"immediate_upstream", "immediate_downstream"}]
    return direct[:2]


def run(episode_id: str, max_steps: int) -> dict[str, Any]:
    case = load(CONFIG)
    episode_dir = RUNS / "episodes" / episode_id
    manifest_path = episode_dir / "manifest.json"
    if not manifest_path.exists():
        call_json("commit_resize.py", ["init", episode_id])
    trajectory = episode_dir / "trajectory"
    events_path = trajectory / "events.jsonl"
    runner_path = trajectory / "frontier_runner_state.json"
    summary_path = trajectory / "frontier_summary.json"
    report_path = trajectory / "frontier_report.md"
    runner = load(runner_path) if runner_path.exists() else {
        "step": 0,
        "observations_used": 0,
        "previews_used": 0,
        "commits_used": 0,
        "contexts": {},
        "parent_focus": {},
    }
    budget = {
        "observations_used": int(runner["observations_used"]),
        "observations_max": case["actions"]["max_observation_calls"],
        "previews_used": int(runner["previews_used"]),
        "previews_max": case["actions"]["max_preview_actions"],
        "commits_used": int(runner["commits_used"]),
        "commits_max": case["actions"]["max_committed_actions"],
    }
    terminal = "step_limit_reached"

    for _ in range(max_steps):
        manifest = load(manifest_path)
        current = state_from_manifest(manifest)
        sha = current["sha256"]
        if sha not in runner["contexts"]:
            context = initial_state_context(current, budget, case, runner["parent_focus"].get(sha, []))
            context_path = trajectory / "frontiers" / f"state-{current['index']:03d}-{sha[:12]}.json"
            dump(context_path, context)
            runner["contexts"][sha] = rel(context_path)
        else:
            context = load(ROOT / runner["contexts"][sha])
        if budget["previews_used"] >= budget["previews_max"]:
            terminal = "preview_budget_exhausted"
            break
        proposal = expand_one(context, budget)
        context_path = ROOT / runner["contexts"][sha]
        dump(context_path, context)
        if proposal is None:
            terminal = "no_fresh_action_in_lazy_frontier"
            break

        runner["step"] += 1
        step = runner["step"]
        action = proposal["action"]
        action_path = trajectory / "frontier_actions" / f"step-{step:03d}.json"
        dump(action_path, action)
        preview = call_json("preview_action.py", ["--state", current["path"], "--action", rel(action_path)])
        budget["previews_used"] += 1
        preview_path = RUNS / preview["run_id"] / "preview.json"
        wns, tns = preview.get("delta_wns_ps"), preview.get("delta_tns_ps")
        legal = preview.get("physical_checks", {}).get("check_placement_legal") is True
        accepted = legal and isinstance(wns, (float, int)) and isinstance(tns, (float, int)) and wns > 0 and tns >= 0
        reflection = None
        skill_update = None
        commit = None
        decision = "rejected_by_preview"
        if accepted and budget["commits_used"] < budget["commits_max"]:
            commit = call_json("commit_resize.py", ["commit", episode_id, rel(preview_path)])
            budget["commits_used"] += 1
            decision = "committed" if commit.get("status") == "ok" else "commit_rejected"
        elif legal and action.get("type") == "resize_cell":
            reflection = (
                f"Lazy-frontier preview of {action['instance']} to {action['target_master']} on state {sha[:12]} was legal "
                f"but changed WNS by {wns:.2f} ps and TNS by {tns:.2f} ps. This is state-bound evidence that this equivalent resize is not a monotonic fix."
            )
            skill_update = call_json(
                "skill_memory.py",
                ["add-preview", "--skill", "ECO-RESIZE-NONMONOTONIC-001", "--preview", rel(preview_path), "--relation", "supports", "--reflection", reflection],
            )
        event = {
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "step": step,
            "state_before": current,
            "action": action,
            "action_artifact": rel(action_path),
            "policy": "lazy_frontier_rule_policy",
            "rationale": {
                "selected_by": "lazy frontier priority: accepted-action neighbor > outcome-driven local frontier > global critical arc",
                "agenda_node": proposal["node"],
                "diagnosis": proposal["diagnosis"],
                "state_context": runner["contexts"][sha],
            },
            "preview_artifact": rel(preview_path),
            "outcome": {
                "status": preview.get("status"),
                "physical_legal": legal,
                "delta_wns_ps": wns,
                "delta_tns_ps": tns,
                "fidelity_note": preview.get("fidelity_note"),
            },
            "decision": decision,
            "reflection": reflection,
            "skill_update": skill_update,
            "commit": commit,
        }
        append_event(events_path, event)
        if decision == "committed":
            new_sha = commit["current_state"]["sha256"]
            runner["parent_focus"][new_sha] = focus_from_commit(commit, event)
        runner.update({"observations_used": budget["observations_used"], "previews_used": budget["previews_used"], "commits_used": budget["commits_used"]})
        dump(runner_path, runner)
    else:
        terminal = "step_limit_reached"

    manifest = load(manifest_path)
    current = state_from_manifest(manifest)
    summary = {
        "status": "ok",
        "operation": "run-lazy-frontier",
        "episode_id": episode_id,
        "terminal_reason": terminal,
        "current_state": current,
        "budgets": budget,
        "trajectory": {"events": rel(events_path), "frontier_runner_state": rel(runner_path), "frontier_report": rel(report_path)},
        "contracts": {"automatic_repair_invoked": False, "reference_odb_modified": False, "frontier_is_outcome_driven": True, "rationale_is_structured_and_auditable": True},
    }
    dump(summary_path, summary)
    render_report(summary, events_path, report_path)
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Run a lazy-frontier, state-bound ECO rule-policy episode.")
    parser.add_argument("episode_id")
    parser.add_argument("--max-steps", type=int, default=6)
    args = parser.parse_args()
    try:
        result = run(args.episode_id, args.max_steps)
    except (RuntimeError, ValueError, FileNotFoundError, json.JSONDecodeError) as error:
        result = {"status": "error", "operation": "run-lazy-frontier", "episode_id": args.episode_id, "error": str(error)}
    print(json.dumps(result, indent=2))
    if result["status"] == "error":
        raise SystemExit(2)


if __name__ == "__main__":
    main()
