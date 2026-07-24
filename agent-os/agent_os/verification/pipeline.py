"""Verifier pipeline. Composes deterministic checks (schema, business rules,
evidence coverage, contradiction hooks, tool-result validation) and an optional
model-based critique into a single acceptance decision with corrections.

Correction loops are bounded by the kernel via ``RunState.correction_count`` and
the verifier's ``retry_recommended``; the kernel enforces a hard limit.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

from agent_os.state.schema import RunState, VerificationFinding, VerificationSummary

if TYPE_CHECKING:
    from agent_os.graphs.executor import NodeContext


class Check(ABC):
    name: str = "check"
    severity: str = "error"

    @abstractmethod
    async def run(self, ctx: NodeContext, state: RunState) -> VerificationFinding: ...


class Verifier:
    """Runs a list of checks and computes a weighted score and acceptance."""

    def __init__(
        self,
        checks: list[Check],
        *,
        acceptance_threshold: float = 0.75,
        max_corrections: int = 2,
    ) -> None:
        self.checks = checks
        self.acceptance_threshold = acceptance_threshold
        self.max_corrections = max_corrections

    async def verify(self, ctx: NodeContext, state: RunState) -> VerificationSummary:
        findings: list[VerificationFinding] = []
        for check in self.checks:
            try:
                findings.append(await check.run(ctx, state))
            except Exception as exc:
                findings.append(
                    VerificationFinding(
                        check=check.name,
                        severity="error",
                        passed=False,
                        message=f"check raised: {exc}",
                    )
                )

        total = len(findings) or 1
        passed_count = sum(1 for f in findings if f.passed)
        score = passed_count / total
        has_error = any((not f.passed) and f.severity == "error" for f in findings)
        accepted = (score >= self.acceptance_threshold) and not has_error

        required = [f.message for f in findings if not f.passed and f.severity == "error"]
        retry = (not accepted) and state.correction_count < self.max_corrections

        return VerificationSummary(
            passed=accepted,
            score=round(score, 4),
            findings=findings,
            retry_recommended=retry,
            required_corrections=required,
        )
