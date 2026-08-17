#!/usr/bin/env python3
"""DeepSeek policy that creates the formal, auditable ECO system plan."""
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
SYSTEM = """You are the system-planning brain of a constrained post-route ECO experiment.
You receive only visible current-state system evidence, state-bound preview history,
verified skills and reference-only knowledge. You do not receive hidden derate data.

Produce one system_plan that is a falsifiable engineering commitment, not a repair
claim. Select a primary endpoint and at most two target instances ONLY from the
visible primary continuous segment. Every evidence string must quote a numerical or
structural fact present in the context. You must state one alternative hypothesis.
You may name only these mechanisms: cell_delay, net_rc_or_branch_load, mixed, or
insufficient_evidence. Do not invent cell names, net names, actions, buffer locations,
or Tcl. A negative prior preview refutes only its exact state-bound action; it never
proves the case unfixable. Your experiment_plan must explain what observation or
preview outcome would discriminate the primary and alternative hypotheses.

Return JSON only:
{
  "primary_endpoint": "exact visible endpoint",
  "system_hypothesis": "cell_delay|net_rc_or_branch_load|mixed|insufficient_evidence",
  "supporting_evidence": ["at least two visible facts"],
  "alternative_hypotheses": ["at least one testable alternative"],
  "information_plan": [{"instance": "visible primary-segment instance", "why": "mechanism discriminator"}],
  "experiment_plan": ["one or two mechanism-level experiments, no invented action"],
  "expected_discriminator": "what preview/observation result changes the mechanism conclusion",
  "stop_condition": "evidence-based action-space boundary condition",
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
    try:
        key = os.getenv("DEEPSEEK_API_KEY")
        if not key:
            raise RuntimeError("DEEPSEEK_API_KEY is not set")
        context = json.loads(context_path.read_text(encoding="utf-8"))
        segment = context.get("primary_segment", {})
        visible_instances = {m.get("instance") for m in segment.get("members", []) if m.get("instance")}
        visible_endpoints = {c.get("endpoint") for c in context.get("shared_endpoint_clusters", []) if c.get("endpoint")}
        request = {
            "model": args.model,
            "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": json.dumps(context, ensure_ascii=False)}],
            "stream": False,
            "max_tokens": args.max_tokens,
            "thinking": {"type": "disabled"},
        }
        req = urllib.request.Request("https://api.deepseek.com/chat/completions", data=json.dumps(request).encode(), headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=90) as response:
                raw = json.loads(response.read().decode())
        except urllib.error.HTTPError as error:
            raise RuntimeError(f"DeepSeek HTTP {error.code}: {error.read().decode(errors='replace')[:400]}") from error
        plan = parse(raw.get("choices", [{}])[0].get("message", {}).get("content") or "")
        required = {"primary_endpoint", "system_hypothesis", "supporting_evidence", "alternative_hypotheses", "information_plan", "experiment_plan", "expected_discriminator", "stop_condition", "confidence"}
        if required - plan.keys():
            raise ValueError(f"missing plan fields: {sorted(required - plan.keys())}")
        if plan["primary_endpoint"] not in visible_endpoints:
            raise ValueError("primary_endpoint is not visible in the supplied cluster")
        if plan["system_hypothesis"] not in {"cell_delay", "net_rc_or_branch_load", "mixed", "insufficient_evidence"}:
            raise ValueError("unsupported system_hypothesis")
        information = plan["information_plan"]
        if not isinstance(information, list) or not 1 <= len(information) <= 2:
            raise ValueError("information_plan must contain one or two targets")
        if any(not isinstance(item, dict) or item.get("instance") not in visible_instances for item in information):
            raise ValueError("information_plan contains an instance outside the visible primary segment")
        if not isinstance(plan["supporting_evidence"], list) or len(plan["supporting_evidence"]) < 2:
            raise ValueError("supporting_evidence must have at least two facts")
        if not isinstance(plan["alternative_hypotheses"], list) or not plan["alternative_hypotheses"]:
            raise ValueError("alternative_hypotheses must not be empty")
        if not isinstance(plan["confidence"], (int, float)) or not 0 <= plan["confidence"] <= 1:
            raise ValueError("confidence must be in [0,1]")
        run = RUNS / datetime.now().strftime("deepseek-system-plan-%Y%m%d-%H%M%S")
        run.mkdir(parents=True, exist_ok=False)
        artifact = run / "system_plan.json"
        result: dict[str, Any] = {"status": "ok", "model": args.model, "system_plan": plan, "usage": raw.get("usage"), "context": str(context_path.resolve().relative_to(ROOT.resolve())), "artifact": str(artifact.relative_to(ROOT)), "contract": {"api_key_logged": False, "hidden_derate_access": False, "openroad_invoked": False, "targets_from_visible_segment": True}}
        artifact.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    except (RuntimeError, ValueError, OSError, json.JSONDecodeError) as error:
        result = {"status": "error", "operation": "deepseek_system_plan_policy", "error": str(error)}
    print(json.dumps(result, indent=2, ensure_ascii=False))
    if result["status"] == "error":
        raise SystemExit(2)


if __name__ == "__main__":
    main()
