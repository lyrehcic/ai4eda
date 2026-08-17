#!/usr/bin/env python3
"""PRIVATE buffer-atom preflight for the JPEG/ASAP7 mixed-action benchmark.

This program is deliberately excluded from all agent contracts.  It derives a
small set of explicit branch-buffer templates from the reference DEF topology,
tests each under the same placement-RC timing model before/after the operation,
and emits only aggregate counts.  Target instances, nets, pins, locations and
raw logs remain in the private oracle workspace.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
ORFS = Path("/mnt/d/OpenROAD/OpenROAD-flow-scripts")
BASE_ODB = ORFS / "flow/results/asap7/jpeg/base/6_final.odb"
BASE_DEF = ORFS / "flow/results/asap7/jpeg/base/6_final.def"
PRIVATE = ROOT / "oracle_workspace" / "private_buffer_preflight"
DEFAULT_SEED = [
    "u29720", "u29722", "u29729", "u29730", "u29731", "u29732",
    "u29733", "u29736", "u29737", "u29738", "u29739", "u29740",
]


def sha256(path: Path) -> str:
    import hashlib

    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def component_locations(def_text: str) -> dict[str, tuple[float, float]]:
    """Return instance placement locations in microns from the immutable DEF."""
    locations: dict[str, tuple[float, float]] = {}
    for match in re.finditer(r"^\s*-\s+(\S+)\s+\S+(.*?);", def_text, flags=re.MULTILINE | re.DOTALL):
        name, body = match.group(1), match.group(2)
        placed = re.search(r"\+\s+(?:PLACED|FIXED)\s+\(\s*(-?\d+)\s+(-?\d+)\s+\)", body)
        if placed:
            # ASAP7 ORFS DEF uses 1000 database units per micron.
            locations[name] = (int(placed.group(1)) / 1000.0, int(placed.group(2)) / 1000.0)
    return locations


def def_nets(def_text: str) -> list[tuple[str, list[tuple[str, str]]]]:
    """Parse only physical signal-net endpoint tuples from the immutable DEF."""
    match = re.search(r"^NETS\s+\d+\s*;(.*?)^END NETS", def_text, flags=re.MULTILINE | re.DOTALL)
    if not match:
        raise RuntimeError("NETS section not found in reference DEF")
    nets: list[tuple[str, list[tuple[str, str]]]] = []
    for net_match in re.finditer(r"^\s*-\s+(\S+)\s+(.*?);", match.group(1), flags=re.MULTILINE | re.DOTALL):
        net_name, body = net_match.group(1), net_match.group(2)
        endpoints = re.findall(r"\(\s*(\S+)\s+(\S+)\s*\)", body)
        if endpoints:
            nets.append((net_name, endpoints))
    return nets


def buffer_templates(seed: list[str], max_templates: int) -> list[dict[str, Any]]:
    """Create one explicit buffer branch template per seed output, capped privately."""
    text = BASE_DEF.read_text(encoding="utf-8", errors="ignore")
    locations = component_locations(text)
    templates: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    for net_name, endpoints in def_nets(text):
        drivers = [(inst, pin) for inst, pin in endpoints if inst in seed and pin == "Y"]
        if len(drivers) != 1:
            continue
        driver, _ = drivers[0]
        if driver not in locations:
            continue
        for load, load_pin in endpoints:
            if load == driver or load not in locations or load == "PIN":
                continue
            key = (net_name, load, load_pin)
            if key in seen:
                continue
            seen.add(key)
            dx, dy = locations[driver]
            lx, ly = locations[load]
            templates.append(
                {
                    "net": net_name,
                    "load_pin": f"{load}/{load_pin}",
                    "derate_cells": [driver, load],
                    "location_um": [round((dx + lx) / 2.0, 3), round((dy + ly) / 2.0, 3)],
                }
            )
            if len(templates) >= max_templates:
                return templates
    return templates


def metric(log: str, label: str) -> float | None:
    section = re.search(rf"ORACLE\|{label}\s*\r?\n(.*?)(?=ORACLE\||\Z)", log, flags=re.DOTALL)
    if not section:
        return None
    number = re.search(r"(?:wns|tns)\s+(?:max\s+)?([-+]?\d+(?:\.\d+)?)", section.group(1), flags=re.IGNORECASE)
    if not number:
        number = re.search(r"(?<![\w.])[-+]?\d+(?:\.\d+)?", section.group(1))
    return float(number.group(1) if number.lastindex else number.group(0)) if number else None


def sanitized_error_excerpt(log: str) -> str | None:
    """Keep the error semantics but redact private implementation identities."""
    lines = [
        line.strip()
        for line in log.splitlines()
        if re.search(r"(?:^Error:|\[ERROR|\[WARNING RSZ|invalid command|can't read)", line, flags=re.IGNORECASE)
    ]
    if not lines:
        return None
    text = " ".join(lines[:3])
    text = re.sub(r"\b(?:u|n)\d+\b", "<object>", text)
    text = re.sub(r"\boracle_[A-Za-z0-9_]+\b", "<object>", text)
    text = re.sub(r"\b[A-Za-z0-9_/$.-]+/[A-Za-z0-9_/$.-]+\b", "<pin>", text)
    text = re.sub(r"/workspace/[^\s]+", "<path>", text)
    return text[:500]


def sanitized_insert_tail(log: str) -> str | None:
    """Return a redacted, bounded tail after the insert sentinel for diagnostics."""
    marker = "ORACLE|INSERT_BEGIN"
    if marker not in log:
        return None
    section = log.split(marker, 1)[1]
    lines = [line.strip() for line in section.splitlines() if line.strip()][:12]
    if not lines:
        return None
    text = " ".join(lines)
    text = re.sub(r"\b(?:u|n)\d+\b", "<object>", text)
    text = re.sub(r"\boracle_[A-Za-z0-9_]+\b", "<object>", text)
    text = re.sub(r"\b[A-Za-z0-9_/$.-]+/[A-Za-z0-9_/$.-]+\b", "<pin>", text)
    text = re.sub(r"\b[A-Za-z0-9_]+_ASAP7_75t_R\b", "<libcell>", text)
    text = re.sub(r"/workspace/[^\s]+", "<path>", text)
    text = re.sub(r"\{?-?\d+(?:\.\d+)?\s+-?\d+(?:\.\d+)?\}?", "<location>", text)
    return text[:700]


def tcl_for(template: dict[str, Any], factor: float, index: int) -> str:
    derate = " ".join(template["derate_cells"])
    net = template["net"]
    load_pin = template["load_pin"]
    x, y = template["location_um"]
    buf_name = f"oracle_buf_{index}"
    new_net = f"oracle_buf_net_{index}"
    return f'''set ::env(LIB_FILES) [glob /OpenROAD-flow-scripts/flow/platforms/asap7/lib/NLDM/asap7sc7p5t*RVT*FF*nldm*lib*]
set ::env(REPORTS_DIR) /workspace/oracle
set ::env(SKIP_REPORT_METRICS) 1
source /OpenROAD-flow-scripts/flow/scripts/util.tcl
source /OpenROAD-flow-scripts/flow/scripts/read_liberty.tcl
read_db /workspace/orfs/flow/results/asap7/jpeg/base/6_final.odb
read_sdc /workspace/orfs/flow/results/asap7/jpeg/base/6_final.sdc
source /OpenROAD-flow-scripts/flow/platforms/asap7/setRC.tcl
puts "ORACLE|SETUP_READY"
puts "ORACLE|FILLERS_REMOVE_BEGIN"
remove_fillers
puts "ORACLE|FILLERS_REMOVED"
estimate_parasitics -placement
set_timing_derate -late -cell_delay {factor} [get_cells {{{derate}}}]
puts "ORACLE|DERATE_APPLIED"
puts "ORACLE|BASE_WNS"
report_wns
puts "ORACLE|BASE_TNS"
report_tns
puts "ORACLE|BASE_TIMING_DONE"
puts "ORACLE|INSERT_BEGIN"
insert_buffer -buffer_cell BUFx2_ASAP7_75t_R -load_pins [get_pins {{{load_pin}}}] -location {{{x} {y}}} -buffer_name {buf_name} -net_name {new_net}
puts "ORACLE|INSERT_DONE"
puts "ORACLE|PLACEMENT_BEGIN"
detailed_placement -max_displacement 5
if {{[catch {{check_placement}} placement_err]}} {{ puts "ORACLE|PLACEMENT|0"; puts $placement_err; exit 2 }}
puts "ORACLE|PLACEMENT|1"
estimate_parasitics -placement
puts "ORACLE|CANDIDATE_WNS"
report_wns
puts "ORACLE|CANDIDATE_TNS"
report_tns
puts "ORACLE|RESTORE_BEGIN"
set remove_target [get_cells -hierarchical -quiet *{buf_name}*]
if {{$remove_target eq ""}} {{
  puts "ORACLE|REMOVE_TARGET|0"
  puts "No uniquely named inserted buffer object was found."
  exit 3
}}
puts "ORACLE|REMOVE_TARGET|1"
rsz::remove_buffers_cmd $remove_target
puts "ORACLE|REMOVE_DONE"
detailed_placement -max_displacement 5
if {{[catch {{check_placement}} restore_err]}} {{ puts "ORACLE|RESTORE_PLACEMENT|0"; puts $restore_err; exit 2 }}
puts "ORACLE|RESTORE_PLACEMENT|1"
estimate_parasitics -placement
puts "ORACLE|RESTORED_WNS"
report_wns
puts "ORACLE|RESTORED_TNS"
report_tns
exit
'''


def evaluate(private_dir: Path, template: dict[str, Any], factor: float, index: int) -> dict[str, Any]:
    tcl = private_dir / f"buffer-{index:02d}.tcl"
    tcl.write_text(tcl_for(template, factor, index), encoding="utf-8")
    command = [
        "docker", "run", "--rm", "-u", f"{os.getuid()}:{os.getgid()}",
        "-v", f"{ORFS}:/workspace/orfs", "-v", f"{ROOT}:/workspace/agent",
        "-w", "/workspace/agent", "openroad/orfs", "bash", "-lc",
        f"source /OpenROAD-flow-scripts/env.sh && openroad -exit /workspace/agent/{tcl.relative_to(ROOT)}",
    ]
    completed = subprocess.run(command, cwd=ROOT, text=True, capture_output=True)
    log = completed.stdout + completed.stderr
    (private_dir / f"buffer-{index:02d}.log").write_text(log, encoding="utf-8")
    base_wns, base_tns = metric(log, "BASE_WNS"), metric(log, "BASE_TNS")
    candidate_wns, candidate_tns = metric(log, "CANDIDATE_WNS"), metric(log, "CANDIDATE_TNS")
    restored_wns, restored_tns = metric(log, "RESTORED_WNS"), metric(log, "RESTORED_TNS")
    removed_counts = [int(value) for value in re.findall(r"\[INFO RSZ-0026\] Removed (\d+) buffers\.", log)]
    removed_count = removed_counts[-1] if removed_counts else None
    sentinels = {
        "setup_ready": "ORACLE|SETUP_READY" in log,
        "derate_applied": "ORACLE|DERATE_APPLIED" in log,
        "base_wns_reached": "ORACLE|BASE_WNS" in log,
        "base_tns_reached": "ORACLE|BASE_TNS" in log,
        "base_timing_done": "ORACLE|BASE_TIMING_DONE" in log,
        "fillers_remove_begin": "ORACLE|FILLERS_REMOVE_BEGIN" in log,
        "fillers_removed": "ORACLE|FILLERS_REMOVED" in log,
        "insert_begin": "ORACLE|INSERT_BEGIN" in log,
        "insert_done": "ORACLE|INSERT_DONE" in log,
        "placement_begin": "ORACLE|PLACEMENT_BEGIN" in log,
        "placement_legal": "ORACLE|PLACEMENT|1" in log,
        "candidate_timing_reached": "ORACLE|CANDIDATE_WNS" in log and "ORACLE|CANDIDATE_TNS" in log,
        "restore_begin": "ORACLE|RESTORE_BEGIN" in log,
        "remove_target_resolved": "ORACLE|REMOVE_TARGET|1" in log,
        "remove_done": "ORACLE|REMOVE_DONE" in log,
        "removed_exactly_one": removed_count == 1,
        "restore_placement_legal": "ORACLE|RESTORE_PLACEMENT|1" in log,
        "restored_timing_reached": "ORACLE|RESTORED_WNS" in log and "ORACLE|RESTORED_TNS" in log,
    }
    if not sentinels["setup_ready"]:
        failure_category = "tool_setup_not_reached"
    elif not sentinels["derate_applied"]:
        failure_category = "derate_application_failed"
    elif not sentinels["base_timing_done"]:
        failure_category = "base_timing_not_completed"
    elif not sentinels["fillers_removed"]:
        failure_category = "filler_removal_failed"
    elif not sentinels["insert_begin"]:
        failure_category = "preinsert_control_flow_failed"
    elif not sentinels["insert_done"]:
        failure_category = "insert_buffer_failed"
    elif not sentinels["placement_legal"]:
        failure_category = "incremental_placement_or_legality_failed"
    elif not sentinels["candidate_timing_reached"]:
        failure_category = "candidate_timing_not_reached"
    elif not sentinels["remove_target_resolved"] or not sentinels["remove_done"] or not sentinels["removed_exactly_one"]:
        failure_category = "remove_buffer_targeting_failed"
    elif not sentinels["restore_placement_legal"] or not sentinels["restored_timing_reached"]:
        failure_category = "remove_buffer_roundtrip_failed"
    elif completed.returncode != 0:
        failure_category = "unexpected_tool_exit"
    else:
        failure_category = "ok"
    legal = failure_category == "ok"
    return {
        "legal": legal,
        "failure_category": failure_category,
        "sentinels": sentinels,
        "sanitized_error": sanitized_error_excerpt(log),
        "sanitized_insert_tail": sanitized_insert_tail(log),
        "base_wns_ps": base_wns,
        "base_tns_ps": base_tns,
        "candidate_wns_ps": candidate_wns,
        "candidate_tns_ps": candidate_tns,
        "restored_wns_ps": restored_wns,
        "restored_tns_ps": restored_tns,
        "removed_buffer_count": removed_count,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="PRIVATE branch-buffer atom preflight.")
    parser.add_argument("--max-templates", type=int, default=8)
    parser.add_argument("--factor", type=float, default=1.25)
    parser.add_argument("--seed-instances", default=",".join(DEFAULT_SEED))
    parser.add_argument("--catalog-only", action="store_true", help="Report only aggregate template count; run no STA.")
    parser.add_argument("--diagnose", action="store_true", help="Emit one redacted error excerpt for the first failed template.")
    args = parser.parse_args()
    private_dir = PRIVATE / datetime.now().strftime("preflight-%Y%m%d-%H%M%S")
    private_dir.mkdir(parents=True, exist_ok=False)
    try:
        templates = buffer_templates([x.strip() for x in args.seed_instances.split(",") if x.strip()], args.max_templates)
        if not templates:
            raise RuntimeError("buffer topology discovery produced no private branch templates")
        if args.catalog_only:
            result = {
                "status": "ok",
                "operation": "private_buffer_template_preflight",
                "agent_visibility": "hidden",
                "base_odb_sha256": sha256(BASE_ODB),
                "templates_discovered": len(templates),
                "sta_evaluations_run": 0,
                "disclosure": "No instance, net, load pin, location, factor or buffer cell is emitted.",
            }
        else:
            outcomes = [evaluate(private_dir, template, args.factor, index) for index, template in enumerate(templates, start=1)]
            valid = [
                outcome for outcome in outcomes
                if outcome["legal"]
                and all(outcome[key] is not None for key in ("base_wns_ps", "base_tns_ps", "candidate_wns_ps", "candidate_tns_ps", "restored_wns_ps", "restored_tns_ps"))
            ]
            negative = [outcome for outcome in valid if outcome["base_wns_ps"] < 0 and outcome["base_tns_ps"] < 0]
            positive = [outcome for outcome in negative if outcome["candidate_wns_ps"] > outcome["base_wns_ps"] and outcome["candidate_tns_ps"] >= outcome["base_tns_ps"]]
            roundtrip = [
                outcome for outcome in valid
                if abs(outcome["restored_wns_ps"] - outcome["base_wns_ps"]) <= 0.01
                and abs(outcome["restored_tns_ps"] - outcome["base_tns_ps"]) <= 0.01
            ]
            failure_modes = {
                "tool_setup_not_reached": 0,
                "derate_application_failed": 0,
                "base_timing_not_completed": 0,
                "filler_removal_failed": 0,
                "preinsert_control_flow_failed": 0,
                "insert_buffer_failed": 0,
                "incremental_placement_or_legality_failed": 0,
                "candidate_timing_not_reached": 0,
                "remove_buffer_targeting_failed": 0,
                "remove_buffer_roundtrip_failed": 0,
                "unexpected_tool_exit": 0,
                "ok": 0,
            }
            for outcome in outcomes:
                failure_modes[outcome["failure_category"]] += 1
            result = {
                "status": "ok",
                "operation": "private_buffer_atom_preflight",
                "agent_visibility": "hidden",
                "base_odb_sha256": sha256(BASE_ODB),
                "templates_discovered": len(templates),
                "sta_evaluations_run": len(outcomes),
                "legal_evaluations": len(valid),
                "negative_base_evaluations": len(negative),
                "positive_or_nonregressing_buffer_atoms": len(positive),
                "exact_insert_remove_roundtrips": len(roundtrip),
                "execution_failure_modes": failure_modes,
                "disclosure": "No instance, net, load pin, location, factor, buffer cell, action order or raw oracle artifact is emitted.",
            }
            if args.diagnose:
                first_failure = next((outcome for outcome in outcomes if outcome["failure_category"] != "ok"), None)
                result["sanitised_first_failure"] = {
                    "category": first_failure["failure_category"] if first_failure else None,
                    "stages_reached": first_failure["sentinels"] if first_failure else None,
                    "error_excerpt": first_failure["sanitized_error"] if first_failure else None,
                    "insert_log_tail": first_failure["sanitized_insert_tail"] if first_failure else None,
                    "disclosure": "Object names, pins, paths and oracle-specific identifiers are redacted.",
                }
        (private_dir / "sanitized_summary.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
        print(json.dumps(result, indent=2, ensure_ascii=False))
    except Exception as error:
        print(json.dumps({"status": "error", "operation": "private_buffer_atom_preflight", "error": str(error)}, indent=2, ensure_ascii=False))
        raise SystemExit(2)


if __name__ == "__main__":
    main()
