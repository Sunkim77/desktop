"""Compatibility rules between runtime, graph, state-schema, and checkpoint versions."""

from __future__ import annotations

from dataclasses import dataclass

from agent_os import __version__ as RUNTIME_VERSION
from agent_os.state.schema import CHECKPOINT_VERSION, STATE_SCHEMA_VERSION


def _parse(v: str) -> tuple[int, int, int]:
    parts = v.split("-")[0].split(".")
    nums = [int(p) for p in parts[:3]] + [0, 0, 0]
    return nums[0], nums[1], nums[2]


def semver_gte(a: str, b: str) -> bool:
    return _parse(a) >= _parse(b)


@dataclass
class CompatReport:
    compatible: bool
    reasons: list[str]


def check_manifest_compat(
    runtime_min_version: str,
    state_schema_version: int,
    checkpoint_version: int,
) -> CompatReport:
    reasons: list[str] = []
    if not semver_gte(RUNTIME_VERSION, runtime_min_version):
        reasons.append(f"runtime {RUNTIME_VERSION} < required {runtime_min_version}")
    if state_schema_version > STATE_SCHEMA_VERSION:
        reasons.append(
            f"graph state schema v{state_schema_version} newer than runtime v{STATE_SCHEMA_VERSION}"
        )
    if checkpoint_version > CHECKPOINT_VERSION:
        reasons.append(
            f"graph checkpoint v{checkpoint_version} newer than runtime v{CHECKPOINT_VERSION}"
        )
    return CompatReport(compatible=not reasons, reasons=reasons)


def check_checkpoint_compat(checkpoint_version: int) -> bool:
    """Older or equal checkpoint versions are readable (migrations upgrade state)."""
    return checkpoint_version <= CHECKPOINT_VERSION
