#!/usr/bin/env python3
"""DeepSeek policy for a state-bound, action-masked ECO controller.

This module is intentionally a decision service, not an OpenROAD executor.
It sees only a compact controller context and can return `preview` for one
listed action_id or `stop`.  The caller must validate the result and perform
all tool execution, preview, commit and rollback gates independently.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "runs"
DEFAULT_MODEL = os.getenv("DEEPSEEK_MODEL", "deepseek-v4-flash")

SYSTEM_PROMPT = """You are the constrained decision policy in a post-route ECO experiment.
Your goal is to choose the next information-rich, legal PREVIEW action or STOP.
You must use only the controller context. You must never infer or request hidden
derate instances/factors, create Tcl, invent cells/nets/pins, alter clocks, or
propose repair_design/repair_timing/automatic optimization. You cannot commit;
commit gates are external. You may choose only one action_id explicitly listed
in action_mask, or STOP. Prior negative previews on the same state SHA are
strong evidence against repeating that exact action. Reference-only literature
is hypothesis guidance, not proof.

Return JSON only in this exact shape:
{
  "decision": "preview" or "stop",
  "action_id": string or null,
  "hypothesis": string,
  "evidence": [string, ...],
  "why_not_other_actions": string,
  "next_frontier_focus": string,
  "confidence": number
}
The evidence list must cite numerical/context facts already present in the
provided controller context. Keep all text concise and auditable."""


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def parse_json_content(content: str) -> dict[str, Any]:
    text = content.strip()
    text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s*```$", "", text)
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ValueError("model response does not contain a JSON object")
    return json.loads(text[start : end + 1])


def validate(decision: dict[str, Any], allowed: set[str]) -> dict[str, Any]:
    required = {"decision", "action_id", "hypothesis", "evidence", "why_not_other_actions", "next_frontier_focus", "confidence"}
    missing = required - decision.keys()
    if missing:
        raise ValueError(f"model JSON missing keys: {sorted(missing)}")
    if decision["decision"] not in {"preview", "stop"}:
        raise ValueError("decision must be preview or stop")
    if decision["decision"] == "preview" and decision["action_id"] not in allowed:
        raise ValueError("selected action_id is not in the current action mask")
    if decision["decision"] == "stop" and decision["action_id"] is not None:
        raise ValueError("stop decision must have action_id null")
    if not isinstance(decision["evidence"], list) or not all(isinstance(item, str) for item in decision["evidence"]):
        raise ValueError("evidence must be a list of strings")
    confidence = decision["confidence"]
    if not isinstance(confidence, (float, int)) or not 0 <= confidence <= 1:
        raise ValueError("confidence must be a number in [0,1]")
    return decision


def invoke(context: dict[str, Any], model: str, max_tokens: int) -> dict[str, Any]:
    key = os.getenv("DEEPSEEK_API_KEY")
    if not key:
        raise RuntimeError("DEEPSEEK_API_KEY is not set")
    action_mask = context.get("action_mask", [])
    allowed = {item.get("action_id") for item in action_mask if item.get("action_id")}
    if not allowed:
        raise ValueError("controller context has no allowed action IDs")
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": json.dumps(context, ensure_ascii=False)},
        ],
        "stream": False,
        "max_tokens": max_tokens,
        # The first policy integration uses no extended-thinking channel because
        # some DeepSeek thinking responses place analysis in a separate field
        # and can leave content empty. The structured context is small; robust
        # JSON action selection matters more than hidden reasoning tokens here.
        "thinking": {"type": "disabled"},
    }
    request = urllib.request.Request(
        "https://api.deepseek.com/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=90) as response:
            raw = response.read().decode("utf-8")
    except urllib.error.HTTPError as error:
        body = error.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"DeepSeek HTTP {error.code}: {body[:600]}") from error
    except urllib.error.URLError as error:
        raise RuntimeError(f"DeepSeek connection error: {error.reason}") from error
    response_json = json.loads(raw)
    message = response_json.get("choices", [{}])[0].get("message", {})
    content = message.get("content")
    if not isinstance(content, str):
        raise RuntimeError("DeepSeek response has no textual content")
    try:
        selected = validate(parse_json_content(content), allowed)
    except (ValueError, json.JSONDecodeError) as error:
        # No key or headers are included; this excerpt is solely for output
        # format diagnosis and is limited to prevent prompt/log bloat.
        raise RuntimeError(f"invalid DeepSeek decision JSON: {error}; content_excerpt={content[:500]!r}") from error
    return {
        "status": "ok",
        "operation": "deepseek_policy",
        "model": model,
        "decision": selected,
        "usage": response_json.get("usage"),
        "policy_contract": {
            "openroad_invoked": False,
            "odb_modified": False,
            "selected_only_from_action_mask": True,
            "api_key_logged": False,
        },
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Call DeepSeek as an action-masked ECO decision policy.")
    parser.add_argument("--context", required=True, help="Controller context JSON, relative to project root or absolute")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument("--max-tokens", type=int, default=1600)
    args = parser.parse_args()
    path = Path(args.context)
    path = path if path.is_absolute() else ROOT / path
    try:
        context = read_json(path)
        result = invoke(context, args.model, args.max_tokens)
        run_id = datetime.now().strftime("deepseek-policy-%Y%m%d-%H%M%S")
        output_path = RUNS / run_id / "decision.json"
        output_path.parent.mkdir(parents=True, exist_ok=False)
        result["context"] = str(path.resolve().relative_to(ROOT.resolve()))
        result["decision_artifact"] = str(output_path.relative_to(ROOT))
        output_path.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    except (RuntimeError, ValueError, FileNotFoundError, json.JSONDecodeError) as error:
        result = {"status": "error", "operation": "deepseek_policy", "error": str(error)}
    print(json.dumps(result, indent=2, ensure_ascii=False))
    if result["status"] == "error":
        raise SystemExit(2)


if __name__ == "__main__":
    main()
