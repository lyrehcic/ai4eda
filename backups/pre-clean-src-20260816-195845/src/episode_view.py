#!/usr/bin/env python3
"""Render an auditable, human-readable view of an ECO episode trajectory."""

import argparse
import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "runs"
SKILLS = ROOT / "skills" / "eco_memory" / "cards"


def load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def read_events(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def fmt(value: Any, digits: int = 2) -> str:
    if isinstance(value, (float, int)):
        return f"{value:.{digits}f}"
    return "—" if value is None else str(value)


def build_markdown(episode_id: str, events: list[dict[str, Any]], manifest: dict[str, Any]) -> str:
    lines: list[str] = [
        "# ECO Episode Audit View",
        "",
        f"**Episode:** `{episode_id}`  ",
        "**Policy:** `rule_policy_baseline` unless an event states otherwise.  ",
        "**Evidence policy:** The view contains structured observations, hypotheses, tool results and decisions. It deliberately does not represent opaque private reasoning as evidence.",
        "",
        "## State tree",
        "",
        "| State | Parent | Origin | SHA-256 (prefix) |",
        "|---|---:|---|---|",
    ]
    for state in manifest.get("states", []):
        lines.append(
            f"| `state_{state['index']:03d}` | {state.get('parent_state_index', '—')} | {state.get('origin', '—')} | `{state.get('sha256', '')[:16]}` |"
        )

    lines.extend([
        "",
        "## Decision ledger",
        "",
        "| Step | State | Selected action | Cell / net mechanism observed | ΔWNS ps | ΔTNS ps | Decision |",
        "|---:|---|---|---|---:|---:|---|",
    ])
    for event in events:
        action = event.get("action", {})
        diag = event.get("rationale", {}).get("diagnosis", {})
        mechanism = (
            f"cell={fmt(diag.get('local_cell_arc_delay_ps'))} ps; "
            f"next-net={fmt(diag.get('immediate_next_net_delay_ps'))} ps; "
            f"ratio={fmt(diag.get('next_net_to_cell_ratio'), 3)}"
        )
        target = action.get("instance") or ",".join(action.get("load_pins", [])) or "—"
        lines.append(
            f"| {event.get('step')} | `state_{event.get('state_before', {}).get('index', 0):03d}` | "
            f"`{action.get('type', '—')}` `{target}` → `{action.get('target_master', action.get('buffer_cell', '—'))}` | "
            f"{mechanism} | {fmt(event.get('outcome', {}).get('delta_wns_ps'))} | "
            f"{fmt(event.get('outcome', {}).get('delta_tns_ps'))} | **{event.get('decision', '—')}** |"
        )

    lines.extend(["", "## Per-step engineering rationale and evidence", ""])
    for event in events:
        action = event.get("action", {})
        diag = event.get("rationale", {}).get("diagnosis", {})
        lines.extend([
            f"### Step {event.get('step')}: `{action.get('type')}` on `{action.get('instance', action.get('load_pins'))}`",
            "",
            f"**Selection rule:** {event.get('rationale', {}).get('selected_by', '—')}",
            "",
            f"**Visible/local evidence:** target `{diag.get('target', '—')}` had a visible arc of {fmt(diag.get('visible_arc_delay_ps'))} ps, local cell arc of {fmt(diag.get('local_cell_arc_delay_ps'))} ps, immediate next-net delay of {fmt(diag.get('immediate_next_net_delay_ps'))} ps, and output-load count of {fmt(diag.get('output_net_load_count'), 0)}.",
            "",
            "**Neighborhood frontier:** " + (", ".join(
                f"`{node.get('instance')}` ({node.get('relation')})" for node in diag.get("neighborhood_frontier", [])
            ) or "none captured") + ".",
            "",
            f"**Preview evidence:** legal placement = `{event.get('outcome', {}).get('physical_legal')}`; ΔWNS = {fmt(event.get('outcome', {}).get('delta_wns_ps'))} ps; ΔTNS = {fmt(event.get('outcome', {}).get('delta_tns_ps'))} ps.",
            "",
            f"**Decision:** `{event.get('decision')}`.",
        ])
        if event.get("reflection"):
            lines.extend(["", f"> **Reflection:** {event['reflection']}"])
        if event.get("skill_update"):
            skill = event["skill_update"].get("skill", {})
            lines.extend(["", f"**Skill update:** `{skill.get('skill_id')}` → confidence `{skill.get('confidence')}`, version `{skill.get('version')}`."])
        if event.get("commit"):
            commit = event["commit"]
            lines.extend([
                "",
                f"**Commit verification:** candidate WNS {fmt(commit.get('candidate', {}).get('wns_ps'))} ps; candidate TNS {fmt(commit.get('candidate', {}).get('tns_ps'))} ps; new state `{commit.get('current_state', {}).get('path')}`.",
            ])
        lines.append("")

    lines.extend(["## Current skill memory", "", "| Skill | Status | Confidence | Version | Evidence | Counterexamples |", "|---|---|---:|---:|---:|---:|"])
    for path in sorted(SKILLS.glob("*.json")):
        card = load(path)
        lines.append(
            f"| `{card.get('skill_id')}` | {card.get('status')} | {fmt(card.get('confidence'))} | {card.get('version')} | "
            f"{len(card.get('evidence', []))} | {len(card.get('counterexamples', []))} |"
        )
    lines.extend([
        "",
        "## Artifact index",
        "",
        "| Artifact type | Location |",
        "|---|---|",
        "| Machine-readable event stream | `trajectory/events.jsonl` |",
        "| Runner counters/cache | `trajectory/runner_state.json` |",
        "| Per-state inventories | `trajectory/inventories/` |",
        "| Atomic action JSON files | `trajectory/actions/` |",
        "| Raw OpenROAD logs | paths recorded by each preview/commit artifact |",
    ])
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="Render a readable audit view for an ECO episode.")
    parser.add_argument("episode_id")
    args = parser.parse_args()
    ep = RUNS / "episodes" / args.episode_id
    manifest_path = ep / "manifest.json"
    if not manifest_path.exists():
        raise SystemExit(f"error: episode does not exist: {args.episode_id}")
    events_path = ep / "trajectory" / "events.jsonl"
    output_path = ep / "trajectory" / "audit_view.md"
    markdown = build_markdown(args.episode_id, read_events(events_path), load(manifest_path))
    output_path.write_text(markdown, encoding="utf-8")
    print(json.dumps({"status": "ok", "episode_id": args.episode_id, "audit_view": str(output_path.relative_to(ROOT)), "event_count": len(read_events(events_path))}, indent=2))


if __name__ == "__main__":
    main()
