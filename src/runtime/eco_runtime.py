#!/usr/bin/env python3
"""Style reminder: this module is the stable, case-scoped infrastructure layer.

It owns only path resolution, JSON artifacts, child-tool invocation and episode
local history.  It must not contain baseline policy, DeepSeek prompts, oracle
answers, timing-repair logic, or hidden-case information.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

from runtime.case_runtime import config_path, load_case

ROOT = Path(__file__).resolve().parents[2]
RUNS = ROOT / "runs"

TOOL_ENTRYPOINTS = {
    "commit_resize.py": "actions/commit_action.py",
    "preview_action.py": "actions/preview_action.py",
    "preview_sequence.py": "actions/preview_sequence.py",
    "observe_dynamic.py": "observations/observe_dynamic.py",
    "inspect_system_cluster.py": "observations/inspect_system_cluster.py",
    "inspect_local_cone_dynamic.py": "observations/inspect_local_cone_dynamic.py",
    "inspect_candidates_dynamic.py": "observations/inspect_candidates_dynamic.py",
    "measure_ppa.py": "observations/measure_ppa.py",
    "deepseek_system_plan_policy.py": "agents/policies/deepseek_system_plan_policy.py",
    "deepseek_tool_policy.py": "agents/policies/deepseek_tool_policy.py",
    "skill_memory.py": "agents/memory/skill_memory.py",
    "knowledge_memory.py": "agents/memory/knowledge_memory.py",
    "learn_from_episode.py": "tools/learn_from_episode.py",
}


def load(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def dump(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def rel(path: Path) -> str:
    return str(path.resolve().relative_to(ROOT.resolve()))


def active_case() -> dict[str, Any]:
    """Resolve the case at runner start; never freeze config selection on import."""
    return load_case()


def active_case_path() -> Path:
    return config_path()


def call_json(script: str, args: list[str]) -> dict[str, Any]:
    """Execute one sanctioned project tool and require one successful JSON result."""
    proc = subprocess.run(
        [sys.executable, str(ROOT / "src" / TOOL_ENTRYPOINTS.get(script, script)), *args],
        cwd=ROOT,
        text=True,
        capture_output=True,
    )
    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"{script} did not return JSON: {proc.stdout[-800:]}") from exc
    nonfatal_statuses = {"skipped_writeback"}
    if proc.returncode != 0 or payload.get("status") not in {"ok", *nonfatal_statuses}:
        raise RuntimeError(f"{script} failed: {payload}")
    return payload


def action_key(action: dict[str, Any]) -> str:
    return f"{action.get('type')}|" + json.dumps(action, sort_keys=True, separators=(",", ":"))


def state_from_manifest(manifest: dict[str, Any]) -> dict[str, Any]:
    return manifest["states"][manifest["current_state_index"]]


def compact_skill(skill: dict[str, Any]) -> dict[str, Any]:
    return {
        "skill_id": skill.get("skill_id"),
        "confidence": skill.get("confidence"),
        "version": skill.get("version"),
        "title": skill.get("title"),
    }


def append_event(events_path: Path, event: dict[str, Any]) -> None:
    events_path.parent.mkdir(parents=True, exist_ok=True)
    with events_path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(event, ensure_ascii=False) + "\n")


def episode_state_preview_history(events_path: Path, state_sha: str) -> list[dict[str, Any]]:
    """Read only this episode's state-bound previews; never scan other runs."""
    history: list[dict[str, Any]] = []
    if not events_path.exists():
        return history
    for line in events_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        event = json.loads(line)
        if event.get("state_before", {}).get("sha256") != state_sha:
            continue
        execution = event.get("execution", {})
        if execution.get("tool") != "preview_action":
            continue
        action = execution.get("action")
        if not isinstance(action, dict):
            continue
        history.append(
            {
                "artifact": execution.get("preview"),
                "action": action,
                "action_key": action_key(action),
                "status": "ok",
                "delta_wns_ps": execution.get("delta_wns_ps"),
                "delta_tns_ps": execution.get("delta_tns_ps"),
                "physical_legal": execution.get("physical_legal"),
            }
        )
    return history
