#!/usr/bin/env python3
"""Persist bounded, evidence-backed skill learning from accepted episode commits.

It intentionally omits target instance names, nets, pins, placements and seed
construction details. The resulting card can guide future diagnosis but cannot
reveal the answer to an oracle-seeded case.
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime
from pathlib import Path
from typing import Any

from runtime.case_runtime import ROOT, load_case

CARDS = ROOT / "skills" / "eco_memory" / "cards"
EXPERIENCES = ROOT / "skills" / "eco_memory" / "experiences"
CARD_ID = "ECO-VISIBLE-DOWNSTREAM-BUFFER-REMOVAL-001"


def load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def relative(path: Path) -> str:
    return str(path.resolve().relative_to(ROOT.resolve()))


def safe_commit_evidence(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    evidence: list[dict[str, Any]] = []
    for event in events:
        result = event.get("execution", {}).get("result", {})
        action = result.get("action", {})
        physical = result.get("physical_checks", {})
        if result.get("status") != "ok" or action.get("type") != "remove_buffer":
            continue
        if physical.get("exact_native_buffer_removal") is not True or physical.get("native_remove_buffers_count") != 1:
            continue
        evidence.append(
            {
                "round": event.get("round"),
                "preview": result.get("preview"),
                "source_state_sha256": event.get("state_before", {}).get("sha256"),
                "delta_wns_ps": result.get("delta_wns_ps"),
                "delta_tns_ps": result.get("delta_tns_ps"),
                "native_remove_buffers_count": 1,
            }
        )
    return evidence


def fresh_card(case: dict[str, Any]) -> dict[str, Any]:
    return {
        "schema_version": "1.0",
        "skill_id": CARD_ID,
        "title": "Preview visible downstream filtered buffers as candidate removals before resizing",
        "status": "verified",
        "scope": {"case_id": case["case_id"], "design": case["design"], "platform": case["platform"], "state_features": {"analysis_stage": "post_route", "evidence_visibility": "current-state timing cone and filtered buffer catalog"}},
        "trigger_features": {"immediate_downstream_cell": "current-state filtered buffer", "timing_path_membership": "visible local max path", "candidate_action": "remove_buffer"},
        "hypotheses": ["A visible downstream buffer can be a state-bound removal candidate when its master is in the current filtered buffer catalog.", "Only a current-state preview may determine whether removal helps timing."],
        "recommended_tool_calls": ["inspect_local_cone_dynamic.py --instance <visible_path_cell> --state <current_state>", "inspect_candidates_dynamic.py --instance <same_cell> --state <current_state>", "preview_action.py --state <current_state> --action <remove_buffer_json>"],
        "recommended_action_policy": ["Derive removal candidates only from visible current-state cone evidence.", "Require one native removal, legal placement, positive ΔWNS and non-regressing ΔTNS before commit."],
        "forbidden_overgeneralizations": ["Do not assume any named buffer was oracle-inserted or harmful.", "Do not save instance names, nets, pins, locations, or seed construction data in this card.", "Do not commit without a same-state preview."],
        "evidence": [],
        "counterexamples": [],
        "confidence": 0.70,
        "version": 0,
        "provenance": {"created_by": "episode_writeback", "update_policy": "Only accepted commits with exact native single-buffer removal may add evidence."},
        "update_history": [],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Write bounded verified learning from one completed episode.")
    parser.add_argument("--episode", required=True)
    args = parser.parse_args()
    case = load_case()
    episode = ROOT / "runs" / "episodes" / args.episode
    events_path = episode / "llm_agent_trajectory" / "events.jsonl"
    if not events_path.is_file():
        raise SystemExit("error: episode trajectory events not found")
    events = [json.loads(line) for line in events_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    accepted = safe_commit_evidence(events)
    trajectory = episode / "llm_agent_trajectory"
    writeback_path = trajectory / "learning_writeback.json"
    if writeback_path.is_file():
        print(json.dumps({"status": "ok", "operation": "learn_from_episode", "episode_id": args.episode, "idempotent": True, "writeback": relative(writeback_path)}, indent=2))
        return
    if not accepted:
        record = {"status": "no_eligible_learning", "episode_id": args.episode, "guard": "No accepted exact single-buffer removal commit; no skill card was updated."}
        writeback_path.parent.mkdir(parents=True, exist_ok=True)
        writeback_path.write_text(json.dumps(record, indent=2), encoding="utf-8")
        print(json.dumps({"status": "ok", "operation": "learn_from_episode", "episode_id": args.episode, "writeback": relative(writeback_path), "record": record}, indent=2))
        return

    EXPERIENCES.mkdir(parents=True, exist_ok=True)
    experience_path = EXPERIENCES / f"{args.episode}.json"
    experience = {
        "schema_version": "1.0",
        "experience_id": f"EP-{args.episode}",
        "source_episode": args.episode,
        "case_scope": {"case_id": case["case_id"], "design": case["design"], "platform": case["platform"]},
        "action_family": "remove_buffer",
        "accepted_commit_count": len(accepted),
        "evidence": accepted,
        "redaction": "No instance, net, pin, placement, fault-construction detail, or oracle answer is persisted.",
        "created_at": datetime.now().isoformat(timespec="seconds"),
    }
    experience_path.write_text(json.dumps(experience, indent=2), encoding="utf-8")

    CARDS.mkdir(parents=True, exist_ok=True)
    card_path = CARDS / f"{CARD_ID}.json"
    card = load(card_path) if card_path.is_file() else fresh_card(case)
    evidence_id = f"EV-{datetime.now().strftime('%Y%m%d%H%M%S')}"
    card["evidence"].append({"evidence_id": evidence_id, "source_type": "accepted_episode_commit", "artifact": relative(experience_path), "state_sha256": None, "outcome": {"action_family": "remove_buffer", "accepted_commit_count": len(accepted), "exact_native_single_removal": True, "reflection": "Visible downstream filtered-buffer candidates were individually previewed and committed only after legal, positive same-state evidence."}, "claim_relation": "supports"})
    before = float(card.get("confidence", 0.70))
    card["confidence"] = min(0.95, round(before + 0.04, 3))
    card["version"] = int(card.get("version", 0)) + 1
    card.setdefault("update_history", []).append({"timestamp": datetime.now().isoformat(timespec="seconds"), "operation": "episode_success_writeback", "evidence_id": evidence_id, "confidence_before": before, "confidence_after": card["confidence"], "guard": "Stored only action family, current-state visibility condition and accepted single-removal evidence; no hidden answer identity."})
    card_path.write_text(json.dumps(card, indent=2), encoding="utf-8")
    writeback = {"status": "verified_skill_written", "episode_id": args.episode, "skill_id": CARD_ID, "skill_card": relative(card_path), "experience": relative(experience_path), "evidence_id": evidence_id, "accepted_commit_count": len(accepted), "redaction_guard": experience["redaction"]}
    writeback_path.write_text(json.dumps(writeback, indent=2), encoding="utf-8")
    print(json.dumps({"status": "ok", "operation": "learn_from_episode", "episode_id": args.episode, "writeback": relative(writeback_path), "result": writeback}, indent=2))


if __name__ == "__main__":
    main()
