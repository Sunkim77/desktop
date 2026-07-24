"""Reusable verification checks. Domains compose these plus their own."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from pydantic import BaseModel

from agent_os.state.schema import RunState, VerificationFinding
from agent_os.verification.pipeline import Check

if TYPE_CHECKING:
    from agent_os.graphs.executor import NodeContext


class SchemaCheck(Check):
    """Validates the domain output against a Pydantic model."""

    name = "schema"

    def __init__(
        self, model: type[BaseModel], output_getter: Callable[[RunState], dict | None]
    ) -> None:
        self.model = model
        self.output_getter = output_getter

    async def run(self, ctx: NodeContext, state: RunState) -> VerificationFinding:
        data = self.output_getter(state)
        if data is None:
            return VerificationFinding(
                check=self.name, severity="error", passed=False, message="no output to validate"
            )
        try:
            self.model.model_validate(data)
            return VerificationFinding(check=self.name, passed=True, message="schema valid")
        except Exception as exc:
            return VerificationFinding(
                check=self.name, severity="error", passed=False, message=f"schema invalid: {exc}"
            )


class EvidenceCoverageCheck(Check):
    """Fails if the fraction of findings backed by evidence is below a threshold."""

    name = "evidence_coverage"

    def __init__(self, min_coverage: float = 0.6) -> None:
        self.min_coverage = min_coverage

    async def run(self, ctx: NodeContext, state: RunState) -> VerificationFinding:
        findings = state.domain.get("findings", [])
        if not findings:
            return VerificationFinding(
                check=self.name, severity="error", passed=False, message="no findings present"
            )
        with_evidence = sum(1 for f in findings if f.get("evidence_ids"))
        coverage = with_evidence / len(findings)
        passed = coverage >= self.min_coverage
        return VerificationFinding(
            check=self.name,
            severity="error",
            passed=passed,
            message=f"evidence coverage {coverage:.2f} (min {self.min_coverage})",
        )


class NoUnsupportedClaimsCheck(Check):
    """Every claim must reference at least one evidence id."""

    name = "no_unsupported_claims"

    async def run(self, ctx: NodeContext, state: RunState) -> VerificationFinding:
        findings = state.domain.get("findings", [])
        unsupported = [f for f in findings if not f.get("evidence_ids")]
        passed = not unsupported
        return VerificationFinding(
            check=self.name,
            severity="warning" if unsupported else "info",
            passed=passed,
            message=(
                "all claims supported" if passed else f"{len(unsupported)} unsupported claim(s)"
            ),
        )


class ContradictionCheck(Check):
    """Hook for contradiction detection. Fails if the domain recorded contradictions
    it did not acknowledge in uncertainties."""

    name = "contradiction"

    async def run(self, ctx: NodeContext, state: RunState) -> VerificationFinding:
        contradictions = state.domain.get("contradictions", [])
        acknowledged = bool(state.record.uncertainties) or not contradictions
        return VerificationFinding(
            check=self.name,
            severity="warning",
            passed=acknowledged,
            message=(
                "no unacknowledged contradictions"
                if acknowledged
                else "contradictions not reflected in uncertainties"
            ),
        )


class RequiredFieldsCheck(Check):
    name = "required_fields"

    def __init__(self, fields: list[str]) -> None:
        self.fields = fields

    async def run(self, ctx: NodeContext, state: RunState) -> VerificationFinding:
        output = state.output or {}
        missing = [f for f in self.fields if not output.get(f)]
        return VerificationFinding(
            check=self.name,
            severity="error",
            passed=not missing,
            message="all required fields present" if not missing else f"missing: {missing}",
        )
