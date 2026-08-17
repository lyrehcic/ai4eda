#!/usr/bin/env python3
"""PRIVATE truth diagnostic for one direct-resize L1 candidate.

No target identity, master name, net/pin, or raw report is emitted.  The script
only establishes whether `replace_cell` changed the selected cell's master and
whether its own through-path or global timing changed under the same STA model.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
ODB = Path("/mnt/d/OpenROAD/OpenROAD-flow-scripts/flow/results/asap7/jpeg/base/6_final.odb")
PRIVATE_ROOT = ROOT / "runs" / "oracle_workspace" / "private_l1_resize_truth"
SAME_PATH = Path(__file__).with_name("oracle_l1_same_path_combo_search.py")
DISCOVERY = Path(__file__).with_name("oracle_l1_reference_path_search.py")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_module(path: Path, name: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot import private module {path.name}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def metric(log: str, label: str) -> float | None:
    section = re.search(rf"ORACLE\|{re.escape(label)}\s*\n(.*?)(?=ORACLE\||\Z)", log, flags=re.DOTALL)
    if not section:
        return None
    for pattern in (r"\bwns\s+(?:max\s+)?(-?\d+(?:\.\d+)?)", r"worst\s+slack(?:\s+max)?\s+(-?\d+(?:\.\d+)?)"):
        found = re.search(pattern, section.group(1), flags=re.IGNORECASE)
        if found:
            return float(found.group(1))
    return None


def min_json_slack(log: str, label: str) -> float | None:
    section = re.search(rf"ORACLE\|{re.escape(label)}_JSON_BEGIN\s*\n(.*?)ORACLE\|{re.escape(label)}_JSON_END", log, flags=re.DOTALL)
    if not section:
        return None
    try:
        payload = json.loads(section.group(1).strip())
    except json.JSONDecodeError:
        return None
    slacks: list[float] = []
    for check in payload.get("checks", []):
        try:
            slacks.append(float(check.get("slack")) * 1e12)
        except (TypeError, ValueError):
            continue
    return min(slacks) if slacks else None


def tcl_for(action: dict[str, str]) -> str:
    return f'''set ::env(LIB_FILES) [glob /OpenROAD-flow-scripts/flow/platforms/asap7/lib/NLDM/asap7sc7p5t*RVT*FF*nldm*lib*]
set ::env(REPORTS_DIR) /workspace/agent/runs/oracle_workspace/private_l1_resize_truth
set ::env(SKIP_REPORT_METRICS) 1
source /OpenROAD-flow-scripts/flow/scripts/util.tcl
source /OpenROAD-flow-scripts/flow/scripts/read_liberty.tcl
read_db /workspace/orfs/flow/results/asap7/jpeg/base/6_final.odb
read_sdc /workspace/orfs/flow/results/asap7/jpeg/base/6_final.sdc
read_spef /workspace/orfs/flow/results/asap7/jpeg/base/6_final.spef
source /OpenROAD-flow-scripts/flow/platforms/asap7/setRC.tcl
set target [get_cells {action['instance']}]
puts "ORACLE|BASE_WNS"
report_wns -digits 6
puts "ORACLE|BASE_THROUGH_JSON_BEGIN"
report_checks -through [get_pins {{{action['instance']}/*}}] -path_delay max -format json -digits 6
puts "ORACLE|BASE_THROUGH_JSON_END"
remove_fillers
if {{[catch {{replace_cell {action['instance']} {action['weak_master']}}} replace_error]}} {{ puts "ORACLE|REPLACE_OK|0"; exit 2 }}
puts "ORACLE|REPLACE_OK|1"
detailed_placement -max_displacement 5
if {{[catch {{check_placement}} placement_error]}} {{ puts "ORACLE|PLACEMENT_OK|0"; exit 2 }}
puts "ORACLE|PLACEMENT_OK|1"
puts "ORACLE|WEAK_WNS"
report_wns -digits 6
puts "ORACLE|WEAK_THROUGH_JSON_BEGIN"
report_checks -through [get_pins {{{action['instance']}/*}}] -path_delay max -format json -digits 6
puts "ORACLE|WEAK_THROUGH_JSON_END"
if {{[catch {{replace_cell {action['instance']} {action['reference_master']}}} restore_error]}} {{ puts "ORACLE|RESTORE_OK|0"; exit 3 }}
puts "ORACLE|RESTORE_OK|1"
detailed_placement -max_displacement 5
if {{[catch {{check_placement}} restore_placement_error]}} {{ puts "ORACLE|RESTORE_PLACEMENT_OK|0"; exit 3 }}
puts "ORACLE|RESTORE_PLACEMENT_OK|1"
puts "ORACLE|RESTORED_WNS"
report_wns -digits 6
puts "ORACLE|RESTORED_THROUGH_JSON_BEGIN"
report_checks -through [get_pins {{{action['instance']}/*}}] -path_delay max -format json -digits 6
puts "ORACLE|RESTORED_THROUGH_JSON_END"
exit
'''


def main() -> None:
    if not ODB.is_file() or not SAME_PATH.is_file() or not DISCOVERY.is_file():
        raise SystemExit("error: private L1 prerequisite module or reference ODB missing")
    same_path = load_module(SAME_PATH, "l1_same_path")
    discovery = load_module(DISCOVERY, "l1_discovery")
    private_dir = PRIVATE_ROOT / datetime.now().strftime("truth-%Y%m%d-%H%M%S")
    private_dir.mkdir(parents=True, exist_ok=False)
    candidates = discovery.discover(private_dir)
    pool = same_path.choose_path_pool(candidates, 1)
    if not pool:
        raise SystemExit("error: no private candidate on selected reference path")
    action = pool[0]
    code, log = discovery.run_tcl(private_dir, "truth", tcl_for(action))
    base_wns = metric(log, "BASE_WNS")
    weak_wns = metric(log, "WEAK_WNS")
    restored_wns = metric(log, "RESTORED_WNS")
    base_through = min_json_slack(log, "BASE_THROUGH")
    weak_through = min_json_slack(log, "WEAK_THROUGH")
    restored_through = min_json_slack(log, "RESTORED_THROUGH")
    result = {
        "status": "ok",
        "operation": "private_oracle_l1_direct_resize_truth_diagnostic",
        "agent_visibility": "hidden",
        "reference_odb_sha256": sha256(ODB),
        "execution": {
            "returncode": code,
            "replace_cell_completed": "ORACLE|REPLACE_OK|1" in log,
            "placement_legal": "ORACLE|PLACEMENT_OK|1" in log,
            "restore_completed": "ORACLE|RESTORE_OK|1" in log,
            "restore_placement_legal": "ORACLE|RESTORE_PLACEMENT_OK|1" in log,
        },
        "timing_delta_ps": {
            "global_wns": round(weak_wns - base_wns, 6) if base_wns is not None and weak_wns is not None else None,
            "through_path_slack": round(weak_through - base_through, 6) if base_through is not None and weak_through is not None else None,
            "restore_global_wns_vs_base": round(restored_wns - base_wns, 6) if base_wns is not None and restored_wns is not None else None,
            "restore_through_slack_vs_base": round(restored_through - base_through, 6) if base_through is not None and restored_through is not None else None,
        },
        "through_path_reports_parsed": {
            "base": base_through is not None,
            "weak": weak_through is not None,
            "restored": restored_through is not None,
        },
        "disclosure": "No instance, master, pin, endpoint, raw timing report or private artifact is emitted.",
    }
    (private_dir / "sanitized_summary.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
