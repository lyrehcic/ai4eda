#!/usr/bin/env python3
"""Masked multi-tool DeepSeek policy for the ECO agent controller."""
from __future__ import annotations

import argparse
import json
import os
import re
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
RUNS = ROOT / "runs"
SYSTEM = """You are the decision brain of a constrained post-route ECO research agent.
You receive only visible controller evidence and a current tool_mask. Select exactly
one item from tool_mask. You may select stop only when stop_allowed is explicitly
true in the controller context. Never infer that the case is unfixable merely from
prior negative previews; they reject only those state-bound actions. Never invent a tool, action, cell, net,
pin, sequence or parameter. Never request hidden derate data, arbitrary Tcl, clock
changes, or automatic repair. You cannot execute tools: the controller validates and
executes the chosen item.

Your role is to make a testable engineering decision from system-level timing-cluster,
local cone, current-ODB candidate, prior preview, PPA and skill evidence. A negative
result refutes only that state-bound action/hypothesis, not the whole case. Prefer
information-rich observations when causal evidence is insufficient. Use a preview only
when an exact action is present in the mask. A sequence is only a temporary two-action
experiment and must use a mask item exactly as supplied.

Return JSON only:
{
 "tool_id": "exact id from tool_mask or stop",
 "hypothesis": "concise, testable claim",
 "evidence": ["facts only from context"],
 "expected_information_gain": "how this result changes the next action",
 "why_not_other_options": "brief comparison",
 "confidence": 0.0
}
"""


def parse(content: str) -> dict[str, Any]:
    content = re.sub(r"^```(?:json)?\s*|\s*```$", "", content.strip(), flags=re.I)
    left, right = content.find("{"), content.rfind("}")
    if left < 0 or right < left:
        raise ValueError("no JSON object in response")
    return json.loads(content[left:right + 1])


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--context", required=True)
    parser.add_argument("--model", default=os.getenv("DEEPSEEK_MODEL", "deepseek-v4-flash"))
    parser.add_argument("--max-tokens", type=int, default=1800)
    args = parser.parse_args()
    context_path = Path(args.context)
    context_path = context_path if context_path.is_absolute() else ROOT / context_path
    result: dict[str, Any]
    try:
        key = os.getenv("DEEPSEEK_API_KEY")
        if not key:
            raise RuntimeError("DEEPSEEK_API_KEY is not set")
        context = json.loads(context_path.read_text(encoding="utf-8"))
        allowed = {entry["id"] for entry in context.get("tool_mask", [])}
        if context.get("stop_allowed") is True:
            allowed.add("stop")
        if not allowed:
            raise ValueError("empty tool mask")
        request_json = {
            "model": args.model,
            "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": json.dumps(context, ensure_ascii=False)}],
            "stream": False,
            "max_tokens": args.max_tokens,
            "thinking": {"type": "disabled"},
        }
        req = urllib.request.Request("https://api.deepseek.com/chat/completions", data=json.dumps(request_json).encode(), headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=90) as response:
                raw = json.loads(response.read().decode())
        except urllib.error.HTTPError as error:
            raise RuntimeError(f"DeepSeek HTTP {error.code}: {error.read().decode(errors='replace')[:400]}") from error
        message = raw.get("choices", [{}])[0].get("message", {})
        decision = parse(message.get("content") or "")
        needed = {"tool_id", "hypothesis", "evidence", "expected_information_gain", "why_not_other_options", "confidence"}
        if needed - decision.keys():
            raise ValueError(f"missing decision fields: {sorted(needed - decision.keys())}")
        if decision["tool_id"] not in allowed:
            raise ValueError("tool_id is not in current tool_mask")
        if not isinstance(decision["evidence"], list) or not all(isinstance(x, str) for x in decision["evidence"]):
            raise ValueError("evidence must be a list of strings")
        if not isinstance(decision["confidence"], (int, float)) or not 0 <= decision["confidence"] <= 1:
            raise ValueError("confidence must be in [0,1]")
        run = RUNS / datetime.now().strftime("deepseek-tool-policy-%Y%m%d-%H%M%S")
        run.mkdir(parents=True, exist_ok=False)
        artifact = run / "decision.json"
        result = {"status": "ok", "model": args.model, "decision": decision, "usage": raw.get("usage"), "context": str(context_path.resolve().relative_to(ROOT.resolve())), "decision_artifact": str(artifact.relative_to(ROOT)), "contract": {"api_key_logged": False, "openroad_invoked": False, "selected_only_from_tool_mask": True}}
        artifact.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    except (RuntimeError, ValueError, FileNotFoundError, json.JSONDecodeError) as error:
        result = {"status": "error", "operation": "deepseek_tool_policy", "error": str(error)}
    print(json.dumps(result, indent=2, ensure_ascii=False))
    if result["status"] == "error":
        raise SystemExit(2)


if __name__ == "__main__":
    main()
