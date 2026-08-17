#!/usr/bin/env python3
"""Retrieve reference-only literature/tool knowledge cards for ECO planning.

Knowledge cards are intentionally not executable skills. They expose a local
translation and required local test, while preserving the rule that only
OpenROAD evidence can create or update verified skills.
"""

import argparse
import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
KNOWLEDGE_DIR = ROOT / "skills" / "eco_memory" / "knowledge"


def compact(card: dict[str, Any]) -> dict[str, Any]:
    return {
        "knowledge_id": card["knowledge_id"],
        "title": card["title"],
        "status": card["status"],
        "source": card["source"],
        "claims": card["claims"],
        "translation_policy": card["translation_policy"],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Retrieve reference-only ECO knowledge cards.")
    parser.add_argument("--limit", type=int, default=6)
    args = parser.parse_args()
    cards: list[dict[str, Any]] = []
    for path in sorted(KNOWLEDGE_DIR.glob("*.json")):
        cards.append(compact(json.loads(path.read_text(encoding="utf-8"))))
    result = {
        "status": "ok",
        "operation": "retrieve-reference-knowledge",
        "knowledge": cards[:args.limit],
        "hard_guard": "Reference-only knowledge may propose a provisional hypothesis or permitted observation/preview. It cannot authorize a commit, bypass action masks, overwrite state, or override local OpenROAD evidence.",
    }
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
