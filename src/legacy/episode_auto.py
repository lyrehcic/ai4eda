#!/usr/bin/env python3
"""One-command, evidence-gated ECO episode runner.

This runner is deliberately a *rule-policy baseline*: its operation selection is
fully deterministic and every OpenROAD result is logged.  It provides the same
interfaces and trajectory schema that the later DeepSeek policy will use.

It may execute only the project's sanctioned tools.  It never invokes
repair_design, repair_timing, automatic rebuffering/sizing/cloning, or clock
period changes.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from case_runtime import config_path

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "runs"
CONFIG = config_path()


def load(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def dump(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def rel(path: Path) -> str:
    return str(path.resolve().relative_to(ROOT.resolve()))


def call_json(script: str, args: list[str]) -> dict[str, Any]:
    proc = subprocess.run(
        [sys.executable, str(ROOT / "src" / script), *args],
        cwd=ROOT,
        text=True,
        capture_output=True,
    )
    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"{script} did not return JSON: {proc.stdout[-800:]}") from exc
    if proc.returncode != 0 or payload.get("status") != "ok":
        raise RuntimeError(f"{script} failed: {payload}")
    return payload


def action_key(action: dict[str, Any]) -> str:
    return f"{action.get('type')}|" + json.dumps(action, sort_keys=True, separators=(",", ":"))


def all_state_preview_history(state_sha: str) -> list[dict[str, Any]]:
    history: list[dict[str, Any]] = []
    for path in RUNS.glob("**/preview.json"):
        try:
            preview = load(path)
        except (OSError, json.JSONDecodeError):
            continue
        if preview.get("state", {}).get("sha256") != state_sha:
            continue
        action = preview.get("action", {})
        if not action.get("type"):
            continue
        history.append(
            {
                "artifact": rel(path),
                "action": action,
                "action_key": action_key(action),
                "status": preview.get("status"),
                "delta_wns_ps": preview.get("delta_wns_ps"),
                "delta_tns_ps": preview.get("delta_tns_ps"),
                "physical_legal": preview.get("physical_checks", {}).get("check_placement_legal"),
            }
        )
    return sorted(history, key=lambda item: item["artifact"])


def state_from_manifest(manifest: dict[str, Any]) -> dict[str, Any]:
    return manifest["states"][manifest["current_state_index"]]


def compact_skill(skill: dict[str, Any]) -> dict[str, Any]:
    return {
        "skill_id": skill.get("skill_id"),
        "confidence": skill.get("confidence"),
        "version": skill.get("version"),
        "title": skill.get("title"),
    }


def diagnosis_from(cone: dict[str, Any], arc: dict[str, Any]) -> dict[str, Any]:
    path = next((p for p in cone.get("local_max_path_summaries", []) if p.get("target_on_data_path")), {})
    through = path.get("through_target", {})
    cell = through.get("cell_arc_delay_ps")
    net = through.get("next_net_delay_ps")
    output_net = through.get("output_point", {}).get("net")
    summary = cone.get("connected_net_summaries", {}).get(output_net or "", {})
    ratio = net / cell if isinstance(cell, (float, int)) and cell and isinstance(net, (float, int)) else None
    frontier: list[dict[str, str]] = []
    for label in ("immediate_upstream", "immediate_downstream"):
        instance = through.get(label, {}).get("instance")
        if instance:
            frontier.append({"instance": instance, "relation": label})
    for load_pin in summary.get("load_pins", [])[:6]:
        pin = load_pin.get("pin", "")
        if "/" in pin:
            frontier.append({"instance": pin.rsplit("/", 1)[0], "relation": "shared_output_net_load"})
    return {
        "target": arc.get("instance"),
        "visible_arc_delay_ps": arc.get("cell_arc_delay_ps"),
        "local_cell_arc_delay_ps": cell,
        "immediate_next_net_delay_ps": net,
        "next_net_to_cell_ratio": round(ratio, 3) if ratio is not None else None,
        "output_net": output_net,
        "output_net_load_count": summary.get("load_count"),
        "neighborhood_frontier": frontier,
        "buffer_assessment": "visible current-state buffer instances may yield explicit remove_buffer templates; insertion remains withheld without a separate placement-policy catalog",
    }


def inventory_state(
    state: dict[str, Any], budget: dict[str, int], case: dict[str, Any]
) -> dict[str, Any]:
    """Build a reusable current-state inventory. Each cone/catalog consumes 2 observations."""
    if budget["observations_used"] + 1 > budget["observations_max"]:
        raise RuntimeError("observation budget exhausted before global observation")
    observed = call_json("observe_dynamic.py", ["--state", state["path"]])
    budget["observations_used"] += 1
    skills = call_json(
        "skill_memory.py",
        ["retrieve", "--case-id", case["case_id"], "--design", case["design"], "--platform", case["platform"], "--limit", "6"],
    )
    knowledge = call_json("knowledge_memory.py", [])
    previous = all_state_preview_history(state["sha256"])
    failed = {
        item["action_key"]
        for item in previous
        if item.get("status") == "ok"
        and isinstance(item.get("delta_wns_ps"), (int, float))
        and item["delta_wns_ps"] <= 0
    }
    candidates: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []
    for arc in observed.get("ranked_critical_cell_arcs", [])[:6]:
        if budget["observations_used"] + 2 > budget["observations_max"]:
            skipped.append({"instance": arc.get("instance", ""), "reason": "observation_budget_remaining_insufficient"})
            break
        instance = arc.get("instance")
        if not instance:
            continue
        cone = call_json("inspect_local_cone_dynamic.py", ["--instance", instance, "--state", state["path"]])
        catalog = call_json("inspect_candidates_dynamic.py", ["--instance", instance, "--state", state["path"]])
        budget["observations_used"] += 2
        templates = catalog.get("legal_action_templates", {})
        fresh_actions = [
            action
            for family in ("resize_cell", "remove_buffer", "insert_buffer")
            for action in templates.get(family, [])
            if isinstance(templates.get(family, []), list) and action_key(action) not in failed
        ]
        if fresh_actions:
            candidates.append(
                {
                    "arc": arc,
                    "diagnosis": diagnosis_from(cone, arc),
                    "actions": fresh_actions,
                    "cone_artifact": cone.get("raw_log"),
                    "catalog_artifact": catalog.get("raw_log"),
                }
            )
        else:
            skipped.append({"instance": instance, "reason": "no fresh current-state resize or removable-buffer candidate"})
    return {
        "state": state,
        "global_observation": {
            "qor": observed.get("qor"),
            "top_reg2reg_paths": observed.get("top_reg2reg_paths", [])[:5],
            "ranked_critical_cell_arcs": observed.get("ranked_critical_cell_arcs", [])[:6],
            "raw_log": observed.get("raw_log"),
        },
        "verified_skills": [compact_skill(s) for s in skills.get("skills", [])],
        "reference_knowledge": [
            {"knowledge_id": k.get("knowledge_id"), "title": k.get("title"), "status": k.get("status")}
            for k in knowledge.get("knowledge", [])
        ],
        "reference_knowledge_guard": knowledge.get("hard_guard"),
        "prior_previews_same_state": previous,
        "excluded_action_keys": sorted(failed),
        "candidates": candidates,
        "skipped_targets": skipped,
    }


def append_event(events_path: Path, event: dict[str, Any]) -> None:
    events_path.parent.mkdir(parents=True, exist_ok=True)
    with events_path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(event, ensure_ascii=False) + "\n")


def render_report(summary: dict[str, Any], events_path: Path, report_path: Path) -> None:
    events: list[dict[str, Any]] = []
    if events_path.exists():
        for line in events_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                events.append(json.loads(line))
    rows = []
    for event in events:
        action = event.get("action", {})
        outcome = event.get("outcome", {})
        rows.append(
            f"| {event.get('step')} | `{action.get('type', '-')}` | `{action.get('instance', action.get('load_pins', '-'))}` | "
            f"{outcome.get('delta_wns_ps', '-')} | {outcome.get('delta_tns_ps', '-')} | {event.get('decision', '-')} |"
        )
    report = "\n".join(
        [
            "# ECO Episode Trajectory Report",
            "",
            "## Run summary",
            "",
            f"- **Episode:** `{summary['episode_id']}`",
            f"- **Status:** `{summary['status']}`",
            f"- **Current state index:** `{summary['current_state']['index']}`",
            f"- **Current state SHA-256:** `{summary['current_state']['sha256']}`",
            f"- **Observation budget:** {summary['budgets']['observations_used']} / {summary['budgets']['observations_max']}",
            f"- **Preview budget:** {summary['budgets']['previews_used']} / {summary['budgets']['previews_max']}",
            f"- **Commit budget:** {summary['budgets']['commits_used']} / {summary['budgets']['commits_max']}",
            "",
            "## Step ledger",
            "",
            "| Step | Action type | Target | ΔWNS ps | ΔTNS ps | Decision |",
            "|---:|---|---|---:|---:|---|",
            *(rows if rows else ["| - | - | - | - | - | No action was previewed. |"]),
            "",
            "## Audit contract",
            "",
            "Every detailed rationale, input action JSON, tool artifact, preview outcome, reflection, skill update and commit decision is stored in `trajectory/events.jsonl`. The report intentionally exposes structured evidence and decision rationale, not opaque private reasoning.",
        ]
    )
    report_path.write_text(report + "\n", encoding="utf-8")


def run_episode(episode_id: str, max_steps: int) -> dict[str, Any]:
    case = load(CONFIG)
    ep = RUNS / "episodes" / episode_id
    manifest_path = ep / "manifest.json"
    if not manifest_path.exists():
        init = call_json("commit_resize.py", ["init", episode_id])
        if init.get("status") != "ok":
            raise RuntimeError(f"episode initialization failed: {init}")
    manifest = load(manifest_path)
    trajectory = ep / "trajectory"
    events_path = trajectory / "events.jsonl"
    summary_path = trajectory / "summary.json"
    report_path = trajectory / "report.md"
    state_path = trajectory / "runner_state.json"
    runner = load(state_path) if state_path.exists() else {
        "observations_used": 0,
        "previews_used": 0,
        "commits_used": 0,
        "step": 0,
        "inventories": {},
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
        if sha not in runner["inventories"]:
            inventory = inventory_state(current, budget, case)
            inventory_path = trajectory / "inventories" / f"state-{current['index']:03d}-{sha[:12]}.json"
            dump(inventory_path, inventory)
            runner["inventories"][sha] = rel(inventory_path)
        else:
            inventory = load(ROOT / runner["inventories"][sha])
            # New previews may have appeared after cached inventory. Recompute only
            # the deduplication set; all costly cone/catalog results stay cached.
            new_history = all_state_preview_history(sha)
            failed = {
                item["action_key"] for item in new_history
                if item.get("status") == "ok" and isinstance(item.get("delta_wns_ps"), (int, float)) and item["delta_wns_ps"] <= 0
            }
            inventory["prior_previews_same_state"] = new_history
            inventory["excluded_action_keys"] = sorted(failed)

        possible: list[dict[str, Any]] = []
        for candidate in inventory.get("candidates", []):
            for action in candidate.get("actions", []):
                if action_key(action) not in set(inventory.get("excluded_action_keys", [])):
                    possible.append({"action": action, "candidate": candidate})
        if not possible:
            terminal = "no_fresh_action_in_cached_inventory"
            break
        if budget["previews_used"] >= budget["previews_max"]:
            terminal = "preview_budget_exhausted"
            break

        choice = possible[0]
        runner["step"] += 1
        step = int(runner["step"])
        action = choice["action"]
        action_path = trajectory / "actions" / f"step-{step:03d}.json"
        dump(action_path, action)
        preview = call_json("preview_action.py", ["--state", current["path"], "--action", rel(action_path)])
        budget["previews_used"] += 1
        preview_path = RUNS / preview["run_id"] / "preview.json"
        delta_wns = preview.get("delta_wns_ps")
        delta_tns = preview.get("delta_tns_ps")
        legal = preview.get("physical_checks", {}).get("check_placement_legal") is True
        accepted = legal and isinstance(delta_wns, (int, float)) and isinstance(delta_tns, (int, float)) and delta_wns > 0 and delta_tns >= 0
        reflection = None
        skill_update = None
        commit = None
        if accepted and budget["commits_used"] < budget["commits_max"]:
            commit = call_json("commit_resize.py", ["commit", episode_id, rel(preview_path)])
            budget["commits_used"] += 1
            decision = "committed" if commit.get("status") == "ok" else "commit_rejected"
        else:
            decision = "rejected_by_preview"
            if action.get("type") == "resize_cell" and legal:
                reflection = (
                    f"Rule-policy preview of {action['instance']} to {action['target_master']} on state {sha[:12]} "
                    f"was legal but changed WNS by {delta_wns:.2f} ps and TNS by {delta_tns:.2f} ps. "
                    "This is state-bound evidence that equivalent upsizing requires preview rather than a monotonic assumption."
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
            "policy": "rule_policy_baseline",
            "rationale": {
                "selected_by": "descending critical cell-arc rank after current-state failed-action exclusion",
                "diagnosis": choice["candidate"]["diagnosis"],
                "verified_skills": inventory.get("verified_skills"),
                "reference_knowledge_guard": inventory.get("reference_knowledge_guard"),
            },
            "preview_artifact": rel(preview_path),
            "outcome": {
                "status": preview.get("status"),
                "physical_legal": legal,
                "delta_wns_ps": delta_wns,
                "delta_tns_ps": delta_tns,
                "fidelity_note": preview.get("fidelity_note"),
            },
            "decision": decision,
            "reflection": reflection,
            "skill_update": skill_update,
            "commit": commit,
        }
        append_event(events_path, event)
        runner.update({
            "observations_used": budget["observations_used"],
            "previews_used": budget["previews_used"],
            "commits_used": budget["commits_used"],
        })
        dump(state_path, runner)
        if decision == "committed":
            # A new state invalidates the previous cached inventory. The next loop
            # observes the new snapshot and starts a new state-bound branch.
            continue
    else:
        terminal = "step_limit_reached"

    manifest = load(manifest_path)
    current = state_from_manifest(manifest)
    summary = {
        "status": "ok",
        "operation": "run",
        "episode_id": episode_id,
        "terminal_reason": terminal,
        "current_state": current,
        "budgets": budget,
        "trajectory": {
            "events": rel(events_path),
            "runner_state": rel(state_path),
            "report": rel(report_path),
        },
        "contracts": {
            "only_allowed_actions": ["resize_cell", "insert_buffer", "remove_buffer", "undo_last_action"],
            "automatic_repair_invoked": False,
            "reference_odb_modified": False,
            "rationale_is_structured_and_auditable": True,
        },
    }
    dump(summary_path, summary)
    render_report(summary, events_path, report_path)
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Run a one-command, evidence-gated ECO rule-policy episode.")
    parser.add_argument("episode_id")
    parser.add_argument("--max-steps", type=int, default=6)
    args = parser.parse_args()
    try:
        result = run_episode(args.episode_id, args.max_steps)
    except (RuntimeError, ValueError, FileNotFoundError, json.JSONDecodeError) as error:
        result = {"status": "error", "operation": "run", "episode_id": args.episode_id, "error": str(error)}
    print(json.dumps(result, indent=2))
    if result["status"] == "error":
        raise SystemExit(2)


if __name__ == "__main__":
    main()
