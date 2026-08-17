#!/usr/bin/env python3
"""One-command JSON + console L1 demonstration runner.

The runner deliberately keeps the lower-level smoke and exact-slack tools intact
for debugging, while presenting one stable demo contract to the user.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from runtime.case_runtime import ROOT

CLEAN_REFERENCE = "/mnt/d/OpenROAD/OpenROAD-flow-scripts/flow/results/asap7/jpeg/base/6_final.odb"
SEED = "cases/jpeg-l1-buffer-seed-01/private/fault_seed.odb"


def parse_json_output(text: str) -> dict[str, Any] | None:
    stripped = text.strip()
    if not stripped:
        return None
    try:
        value = json.loads(stripped)
        return value if isinstance(value, dict) else None
    except json.JSONDecodeError:
        # Preserve a useful result even if a tool emitted a warning before JSON.
        for line in reversed(stripped.splitlines()):
            try:
                value = json.loads(line)
                if isinstance(value, dict):
                    return value
            except json.JSONDecodeError:
                continue
    return None


def run(command: list[str]) -> tuple[int, str, str]:
    completed = subprocess.run(command, cwd=ROOT, text=True, capture_output=True)
    return completed.returncode, completed.stdout, completed.stderr


def measure(label: str, state: str) -> dict[str, Any]:
    command = [
        sys.executable,
        "-m",
        "tools.measure_exact_setup_slack",
        "--label",
        label,
        "--state",
        state,
    ]
    code, stdout, stderr = run(command)
    result = parse_json_output(stdout) or {
        "status": "error",
        "operation": "measure_exact_setup_slack",
        "label": label,
        "error": "measurement did not return JSON",
    }
    result["process_returncode"] = code
    if stderr.strip():
        result["stderr_tail"] = stderr[-1000:]
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Run one complete JSON + console L1 demo.")
    parser.add_argument("episode_id", help="New episode id, for example l1-smoke-demo")
    parser.add_argument("--max-rounds", type=int, default=25)
    parser.add_argument("--no-learning", action="store_true", help="Do not run post-episode learning audit")
    args, extra = parser.parse_known_args()

    os.environ.setdefault("ECO_CASE_CONFIG", "configs/jpeg-l1-buffer-seed-01-private.json")
    os.environ["PYTHONPATH"] = f"{ROOT / 'src'}:{os.environ.get('PYTHONPATH', '')}".rstrip(":")
    started = datetime.now().isoformat(timespec="seconds")
    episode_dir = ROOT / "runs" / "episodes" / args.episode_id
    # The agent's init command owns creation of runs/episodes/<episode_id>.
    # Pre-creating it here makes every fresh demo look like a duplicate episode.
    preexisting_episode = episode_dir.exists()

    agent_command = [
        sys.executable,
        "-m",
        "agents.deepseek_agent_episode",
        args.episode_id,
        "--max-rounds",
        str(args.max_rounds),
        *extra,
    ]
    agent_code, agent_stdout, agent_stderr = run(agent_command)
    agent_result = parse_json_output(agent_stdout) or {
        "status": "error",
        "operation": "deepseek_multi_round_episode",
        "episode_id": args.episode_id,
        "error": "agent did not return JSON",
    }
    if not preexisting_episode and episode_dir.exists():
        trajectory_dir = episode_dir / "llm_agent_trajectory"
        trajectory_dir.mkdir(parents=True, exist_ok=True)
    else:
        trajectory_dir = ROOT / "runs" / "demo_failures" / f"{args.episode_id}-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
        trajectory_dir.mkdir(parents=True, exist_ok=True)
    console_path = trajectory_dir / "demo_console.json"
    console_path.write_text(
        json.dumps({"stdout": agent_stdout, "stderr": agent_stderr, "returncode": agent_code, "preexisting_episode": preexisting_episode}, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    states = agent_result.get("current_state", {}) if isinstance(agent_result, dict) else {}
    final_state = episode_dir / "states" / "state_002.odb"
    if preexisting_episode:
        final_state = ROOT / "__no_reused_episode_state__"
    measurements: dict[str, Any] = {
        "clean_reference": measure("clean_reference", CLEAN_REFERENCE),
        "l1_fault_seed": measure("l1_fault_seed", SEED),
    }
    if final_state.is_file():
        measurements["repaired_final_state"] = measure(f"{args.episode_id}_final_state", str(final_state))
    else:
        measurements["repaired_final_state"] = {
            "status": "not_available",
            "reason": "agent did not produce state_002.odb",
        }

    learning: dict[str, Any] = {"status": "not_attempted"}
    if not args.no_learning and final_state.is_file() and agent_code == 0:
        learn_code, learn_stdout, learn_stderr = run([sys.executable, "-m", "tools.learn_from_episode", "--episode", args.episode_id])
        learning = parse_json_output(learn_stdout) or {"status": "error", "error": "learning writeback did not return JSON"}
        learning["process_returncode"] = learn_code
        if learn_stderr.strip():
            learning["stderr_tail"] = learn_stderr[-1000:]

    summary = {
        "status": "ok" if agent_result.get("status") == "ok" and measurements["repaired_final_state"].get("status") == "ok" else "incomplete",
        "operation": "run_l1_demo",
        "episode_id": args.episode_id,
        "started_at": started,
        "agent": {"command": "python -m agents.deepseek_agent_episode", "returncode": agent_code, "result": agent_result},
        "measurements": measurements,
        "learning": learning,
        "artifacts": {
            "manifest": f"runs/episodes/{args.episode_id}/manifest.json" if not preexisting_episode else None,
            "events": f"runs/episodes/{args.episode_id}/llm_agent_trajectory/events.jsonl" if not preexisting_episode else None,
            "console": str(console_path.relative_to(ROOT)),
            "summary": str((trajectory_dir / "demo_summary.json").relative_to(ROOT)),
        },
        "interpretation": "Exact worst setup slack is read from structured report_checks JSON. A missing repaired state means an incomplete controller run, not a timing result.",
    }
    summary_path = trajectory_dir / "demo_summary.json"
    summary_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(summary, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
