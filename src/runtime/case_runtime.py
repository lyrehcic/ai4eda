"""Case-scoped paths and Tcl setup for auditable ECO benchmark runs.

The default archived case remains compatible with the original runtime derate.
New oracle-verified L1/L2/L3 cases instead declare a private *seed ODB* that
already contains the perturbation and omit ``post_load_tcl``.  This prevents
preview/commit sessions from re-applying a perturbation after an agent action.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
ORFS_ROOT = Path("/mnt/d/OpenROAD/OpenROAD-flow-scripts")
DEFAULT_CONFIG = ROOT / "configs" / "jpeg-local-derate-01-public.json"


def config_path() -> Path:
    raw = os.environ.get("ECO_CASE_CONFIG")
    path = (ROOT / raw).resolve() if raw and not Path(raw).is_absolute() else (Path(raw).resolve() if raw else DEFAULT_CONFIG)
    if not path.is_file():
        raise FileNotFoundError(f"case config not found: {path}")
    try:
        path.relative_to(ROOT.resolve())
    except ValueError as error:
        raise ValueError("case config must be inside the llm-eco-agent project") from error
    return path


def load_case() -> dict[str, Any]:
    return json.loads(config_path().read_text(encoding="utf-8"))


def case_id(case: dict[str, Any]) -> str:
    value = case.get("case_id")
    if not isinstance(value, str) or not value:
        raise ValueError("case config requires a non-empty case_id")
    return value


def _host_path(raw: str) -> Path:
    path = Path(raw)
    return path.resolve() if path.is_absolute() else (ROOT / path).resolve()


def seed_odb_host(case: dict[str, Any]) -> Path:
    runtime = case.get("runtime", {})
    raw = runtime.get("seed_odb")
    if raw is None:
        return ORFS_ROOT / "flow/results/asap7/jpeg/base/6_final.odb"
    if not isinstance(raw, str):
        raise ValueError("runtime.seed_odb must be a project-relative or absolute path")
    path = _host_path(raw)
    if not path.is_file():
        raise FileNotFoundError(f"case seed ODB not found: {path}")
    return path


def container_path(host_path: Path) -> str:
    host_path = host_path.resolve()
    try:
        return "/workspace/agent/" + str(host_path.relative_to(ROOT.resolve()))
    except ValueError:
        try:
            return "/workspace/orfs/" + str(host_path.relative_to(ORFS_ROOT.resolve()))
        except ValueError as error:
            raise ValueError(f"path is neither under project nor ORFS root: {host_path}") from error


def timing_setup_tcl(case: dict[str, Any], stage_markers: bool = False) -> str:
    """Return only deterministic timing setup; never inject repair operations."""
    runtime = case.get("runtime", {})
    sdc = runtime.get("sdc_container_path", "/workspace/orfs/flow/results/asap7/jpeg/base/6_final.sdc")
    spef = runtime.get("spef_container_path", "/workspace/orfs/flow/results/asap7/jpeg/base/6_final.spef")
    rc = runtime.get("rc_tcl_container_path", "/OpenROAD-flow-scripts/flow/platforms/asap7/setRC.tcl")
    # Old archived cases predate the runtime section and retain their original
    # hidden derate behavior. New seed-state cases explicitly set this key to
    # null so no perturbation is re-applied after loading their private ODB.
    post_load = (
        runtime["post_load_tcl_container_path"]
        if "post_load_tcl_container_path" in runtime
        else f"/workspace/agent/cases/{case_id(case)}/hidden/perturbation.tcl"
    )
    lines = [f"read_sdc {sdc}"]
    if stage_markers:
        lines.append('puts "AGENT_STAGE|SDC"')
    lines.append(f"read_spef {spef}")
    if stage_markers:
        lines.append('puts "AGENT_STAGE|SPEF"')
    lines.append(f"source {rc}")
    if stage_markers:
        lines.append('puts "AGENT_STAGE|RC"')
    if post_load:
        lines.append(f"source {post_load}")
        if stage_markers:
            lines.append('puts "AGENT_STAGE|PERTURB"')
    elif stage_markers:
        lines.append('puts "AGENT_STAGE|SEED_STATE"')
    return "\n".join(lines)
