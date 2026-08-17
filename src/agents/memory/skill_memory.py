#!/usr/bin/env python3
"""Queryable and evidence-gated ECO skill memory.

Only parsed OpenROAD preview/commit JSON artifacts may be added as new
experimental evidence.  The tool does not execute OpenROAD or alter any ODB.
"""

import argparse
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
CARDS_DIR = ROOT / "skills" / "eco_memory" / "cards"


def load_card(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def card_path(skill_id: str) -> Path:
    matches = list(CARDS_DIR.glob(f"{skill_id}.json"))
    if len(matches) != 1:
        raise ValueError(f"skill card not found: {skill_id}")
    return matches[0]


def compact(card: dict[str, Any]) -> dict[str, Any]:
    return {
        "skill_id": card["skill_id"],
        "title": card.get("title"),
        "status": card.get("status"),
        "confidence": card.get("confidence"),
        "scope": card.get("scope"),
        "trigger_features": card.get("trigger_features"),
        "hypotheses": card.get("hypotheses"),
        "recommended_tool_calls": card.get("recommended_tool_calls"),
        "recommended_action_policy": card.get("recommended_action_policy"),
        "forbidden_overgeneralizations": card.get("forbidden_overgeneralizations"),
        "evidence_count": len(card.get("evidence", [])),
        "counterexample_count": len(card.get("counterexamples", [])),
        "version": card.get("version"),
    }


def list_cards() -> dict[str, Any]:
    cards = [compact(load_card(path)) for path in sorted(CARDS_DIR.glob("*.json"))]
    return {"status": "ok", "operation": "list", "cards": cards}


def retrieve(case_id: str, design: str, platform: str, limit: int) -> dict[str, Any]:
    matches: list[dict[str, Any]] = []
    for path in CARDS_DIR.glob("*.json"):
        card = load_card(path)
        scope = card.get("scope", {})
        if card.get("status") != "verified":
            continue
        if scope.get("case_id") != case_id or scope.get("design") != design or scope.get("platform") != platform:
            continue
        matches.append(compact(card))
    matches.sort(key=lambda card: (-float(card["confidence"]), card["skill_id"]))
    return {
        "status": "ok",
        "operation": "retrieve",
        "query": {"case_id": case_id, "design": design, "platform": platform},
        "skills": matches[:limit],
        "policy_note": "Retrieved skills constrain ranking and diagnosis. They do not authorize an action without a current-state candidate query and preview.",
    }


def preview_evidence(preview_path: Path, relation: str, reflection: str) -> dict[str, Any]:
    preview = json.loads(preview_path.read_text(encoding="utf-8"))
    if preview.get("status") != "ok":
        raise ValueError("preview artifact status is not ok")
    if preview.get("physical_checks", {}).get("check_placement_legal") is not True:
        raise ValueError("preview artifact did not pass legal placement")
    state = preview.get("state")
    if not isinstance(state, dict) or not state.get("sha256"):
        raise ValueError("preview artifact lacks a state SHA-256; use a generic state-bound preview")
    delta_wns, delta_tns = preview.get("delta_wns_ps"), preview.get("delta_tns_ps")
    if not isinstance(delta_wns, (int, float)) or not isinstance(delta_tns, (int, float)):
        raise ValueError("preview artifact lacks numeric WNS/TNS deltas")
    try:
        artifact = str(preview_path.resolve().relative_to(ROOT.resolve()))
    except ValueError as error:
        raise ValueError("preview artifact must be inside the agent project") from error
    return {
        "evidence_id": f"EV-{datetime.now().strftime('%Y%m%d%H%M%S')}",
        "source_type": "openroad_preview",
        "artifact": artifact,
        "state_sha256": state["sha256"],
        "outcome": {
            "action": preview.get("action"),
            "delta_wns_ps": delta_wns,
            "delta_tns_ps": delta_tns,
            "physical_legal": True,
            "reflection": reflection,
        },
        "claim_relation": relation,
    }


def active_case_id() -> str | None:
    """Read the active case identity from the episode environment when available."""
    config_path = os.environ.get("ECO_CASE_CONFIG")
    if not config_path:
        return None
    path = Path(config_path)
    if not path.is_absolute():
        path = ROOT / path
    try:
        config = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return None
    value = config.get("case_id")
    return value if isinstance(value, str) else None


def add_preview(skill_id: str, preview_path: Path, relation: str, reflection: str) -> dict[str, Any]:
    if relation not in {"supports", "contradicts", "context_only"}:
        raise ValueError("relation must be supports, contradicts or context_only")
    if len(reflection.strip()) < 20:
        raise ValueError("reflection must state a concrete rationale of at least 20 characters")
    path = card_path(skill_id)
    card = load_card(path)
    card_case_id = card.get("scope", {}).get("case_id")
    episode_case_id = active_case_id()
    if card_case_id and episode_case_id and card_case_id != episode_case_id:
        return {
            "status": "skipped_writeback",
            "operation": "add-preview",
            "skill_id": skill_id,
            "reason": "skill scope mismatch; cross-case evidence was not written",
            "card_case_id": card_case_id,
            "active_episode_case_id": episode_case_id,
            "guard": "No cross-case evidence or confidence update was persisted.",
        }
    evidence = preview_evidence(preview_path, relation, reflection.strip())
    target_list = "evidence" if relation == "supports" else "counterexamples"
    card.setdefault(target_list, []).append(evidence)
    old_confidence = float(card.get("confidence", 0.5))
    if relation == "supports":
        new_confidence = min(0.95, round(old_confidence + 0.04, 3))
    elif relation == "contradicts":
        new_confidence = max(0.05, round(old_confidence - 0.07, 3))
    else:
        new_confidence = old_confidence
    card["confidence"] = new_confidence
    promoted = card.get("status") == "provisional" and relation == "supports"
    if promoted:
        card["status"] = "verified"
    card["version"] = int(card.get("version", 0)) + 1
    card.setdefault("update_history", []).append(
        {
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "operation": "add_preview_evidence",
            "evidence_id": evidence["evidence_id"],
            "relation": relation,
            "confidence_before": old_confidence,
            "confidence_after": new_confidence,
            "promoted_to_verified": promoted,
            "guard": "Artifact parsed; status ok; legal placement true; numeric deltas and state SHA-256 present.",
        }
    )
    path.write_text(json.dumps(card, indent=2), encoding="utf-8")
    return {"status": "ok", "operation": "add-preview", "skill": compact(card), "new_evidence": evidence}


def main() -> None:
    parser = argparse.ArgumentParser(description="Read and update evidence-backed ECO skill memory.")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list")
    lookup = sub.add_parser("retrieve")
    lookup.add_argument("--case-id", required=True)
    lookup.add_argument("--design", required=True)
    lookup.add_argument("--platform", required=True)
    lookup.add_argument("--limit", type=int, default=6)
    update = sub.add_parser("add-preview")
    update.add_argument("--skill", required=True)
    update.add_argument("--preview", required=True)
    update.add_argument("--relation", required=True, choices=["supports", "contradicts", "context_only"])
    update.add_argument("--reflection", required=True)
    args = parser.parse_args()
    try:
        if args.command == "list":
            result = list_cards()
        elif args.command == "retrieve":
            result = retrieve(args.case_id, args.design, args.platform, args.limit)
        else:
            preview = Path(args.preview)
            preview = preview if preview.is_absolute() else ROOT / preview
            result = add_preview(args.skill, preview.resolve(), args.relation, args.reflection)
    except (ValueError, FileNotFoundError, json.JSONDecodeError) as error:
        result = {"status": "error", "operation": args.command, "error": str(error)}
    print(json.dumps(result, indent=2))
    if result["status"] == "error":
        raise SystemExit(2)


if __name__ == "__main__":
    main()
