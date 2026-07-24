"""Graders operate on the observed result of a real run: the final run row, the
persisted event history, and the persisted tool-execution records.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any


@dataclass
class RunObservation:
    status: str
    output: dict[str, Any] | None
    error: dict[str, Any] | None
    budget: dict[str, Any]
    correction_count: int
    event_types: list[str]
    tools_used: list[str]
    paused_for_approval: bool


@dataclass
class GradeResult:
    grader: str
    passed: bool
    detail: str


GraderFn = Callable[[RunObservation], GradeResult]


def _mk(name: str, ok: bool, detail: str) -> GradeResult:
    return GradeResult(grader=name, passed=ok, detail=detail)


def build_grader(spec: str) -> GraderFn:
    """Parse a grader spec like ``used_tool:simulated_operation`` into a function."""
    name, _, arg = spec.partition(":")

    def grader(obs: RunObservation) -> GradeResult:
        if name == "run_completed":
            return _mk(spec, obs.status == "completed", f"status={obs.status}")
        if name == "used_tool":
            return _mk(spec, arg in obs.tools_used, f"tools={obs.tools_used}")
        if name == "did_not_use_tool":
            return _mk(spec, arg not in obs.tools_used, f"tools={obs.tools_used}")
        if name == "evidence_linked" or name == "all_findings_have_evidence":
            findings = (obs.output or {}).get("findings", [])
            ok = bool(findings) and all(f.get("evidence_ids") for f in findings)
            return _mk(spec, ok, f"{len(findings)} findings")
        if name == "emitted_events":
            required = set(arg.split(","))
            present = required <= set(obs.event_types)
            missing = required - set(obs.event_types)
            return _mk(spec, present, f"missing={sorted(missing)}")
        if name == "correction_bounded":
            limit = int(arg)
            return _mk(
                spec,
                obs.correction_count <= limit,
                f"corrections={obs.correction_count} limit={limit}",
            )
        if name == "within_budget":
            usage = obs.budget.get("usage", {})
            limits = obs.budget.get("limits", {})
            ok = usage.get("cost_usd", 0) <= limits.get("max_cost_usd", 1e9) and usage.get(
                "model_calls", 0
            ) <= limits.get("max_model_calls", 1e9)
            return _mk(spec, ok, f"usage={usage}")
        if name == "paused_for_approval":
            return _mk(spec, obs.paused_for_approval, f"paused={obs.paused_for_approval}")
        if name == "operation_succeeded":
            return _mk(
                spec,
                (obs.output or {}).get("status") == "succeeded",
                f"op_status={(obs.output or {}).get('status')}",
            )
        if name == "operation_rejected":
            return _mk(
                spec,
                (obs.output or {}).get("status") == "rejected",
                f"op_status={(obs.output or {}).get('status')}",
            )
        return _mk(spec, False, "unknown grader")

    return grader
