#!/usr/bin/env python3
"""Audit skill/knowledge-card use for one immutable agent episode.

The report separates retrieval/prompt injection from explicit model citation and
post-run writeback.  It does not claim causal card use merely because a card
was present in the context.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from runtime.case_runtime import ROOT


def load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def relative(path: Path) -> str:
    return str(path.resolve().relative_to(ROOT.resolve()))


def round_from_context(path: Path) -> int:
    return int(path.stem.split("-")[-1])


def referenced(card: dict[str, Any], decision: dict[str, Any]) -> bool:
    text = json.dumps(decision, ensure_ascii=False)
    identifiers = [card.get("skill_id") or card.get("knowledge_id"), card.get("title")]
    return any(isinstance(value, str) and value and value in text for value in identifiers)


def record_card(records: dict[str, dict[str, Any]], card: dict[str, Any], kind: str, round_id: int) -> None:
    identifier = card["skill_id"] if kind == "skill" else card["knowledge_id"]
    item = records.setdefault(
        identifier,
        {
            "card_id": identifier,
            "kind": kind,
            "title": card.get("title"),
            "retrieved_rounds": [],
            "prompt_injected_rounds": [],
            "explicit_reference_rounds": [],
            "writeback_events": [],
        },
    )
    item["retrieved_rounds"].append(round_id)
    item["prompt_injected_rounds"].append(round_id)


def main() -> None:
    parser = argparse.ArgumentParser(description="Audit card retrieval, injection, citation and writeback for one episode.")
    parser.add_argument("--episode", required=True)
    args = parser.parse_args()
    episode = ROOT / "runs" / "episodes" / args.episode
    events_path = episode / "llm_agent_trajectory" / "events.jsonl"
    contexts = episode / "llm_agent_trajectory" / "contexts"
    if not events_path.is_file() or not contexts.is_dir():
        raise SystemExit("error: episode trajectory events or contexts not found")

    events = [load_line for line in events_path.read_text(encoding="utf-8").splitlines() if line.strip() for load_line in [json.loads(line)]]
    by_round = {event.get("round"): event for event in events if isinstance(event.get("round"), int)}
    skills: dict[str, dict[str, Any]] = {}
    knowledge: dict[str, dict[str, Any]] = {}
    for context_path in sorted(contexts.glob("round-*.json")):
        context = load(context_path)
        round_id = round_from_context(context_path)
        event = by_round.get(round_id, {})
        decision = event.get("decision", {})
        for card in context.get("verified_skills", []):
            if not isinstance(card, dict) or not card.get("skill_id"):
                continue
            record_card(skills, card, "skill", round_id)
            if referenced(card, decision):
                skills[card["skill_id"]]["explicit_reference_rounds"].append(round_id)
        for card in context.get("reference_knowledge", []):
            if not isinstance(card, dict) or not card.get("knowledge_id"):
                continue
            record_card(knowledge, card, "knowledge", round_id)
            if referenced(card, decision):
                knowledge[card["knowledge_id"]]["explicit_reference_rounds"].append(round_id)

    for event in events:
        update = event.get("execution", {}).get("skill_update")
        if not isinstance(update, dict):
            continue
        skill = update.get("skill", {})
        skill_id = skill.get("skill_id")
        if not isinstance(skill_id, str):
            continue
        item = skills.setdefault(skill_id, {"card_id": skill_id, "kind": "skill", "title": skill.get("title"), "retrieved_rounds": [], "prompt_injected_rounds": [], "explicit_reference_rounds": [], "writeback_events": []})
        item["writeback_events"].append({"round": event.get("round"), "operation": update.get("operation"), "evidence_id": update.get("new_evidence", {}).get("evidence_id")})

    learning_path = episode / "llm_agent_trajectory" / "learning_writeback.json"
    automated_writeback = load(learning_path) if learning_path.is_file() else None
    for collection in (skills, knowledge):
        for item in collection.values():
            for field in ("retrieved_rounds", "prompt_injected_rounds", "explicit_reference_rounds"):
                item[field] = sorted(set(item[field]))
            item["usage_status"] = (
                "explicitly_cited" if item["explicit_reference_rounds"] else
                "injected_not_explicitly_cited" if item["prompt_injected_rounds"] else
                "not_used_in_recorded_context"
            )
    result = {
        "status": "ok",
        "operation": "audit_memory_use",
        "episode_id": args.episode,
        "evidence": {"events": relative(events_path), "context_count": len(list(contexts.glob("round-*.json"))), "automated_writeback": relative(learning_path) if learning_path.is_file() else None},
        "skills": sorted(skills.values(), key=lambda item: item["card_id"]),
        "knowledge": sorted(knowledge.values(), key=lambda item: item["card_id"]),
        "episode_writeback": automated_writeback,
        "interpretation_guard": "Prompt injection proves availability, not causal influence. Explicit citation is text-level evidence only; causal attribution requires an ablation or enforced card-citation protocol.",
    }
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
