"""Research domain manifest and graph factory."""

from __future__ import annotations

from agent_os.graphs.contract import DomainManifest, GraphSpec
from agent_os.state.schema import RunState

from domains.research.models import (
    EvidenceItem,
    Finding,
    ResearchInput,
    ResearchReport,
    VerificationSummaryOut,
)
from domains.research.nodes import NODES


def build_report(
    state: RunState,
    *,
    passed: bool,
    score: float,
    findings: list[str] | None = None,
    partial: bool = False,
) -> ResearchReport:
    domain = state.domain
    evidence = [EvidenceItem(**e) for e in domain.get("evidence", [])]
    report_findings = [Finding(**f) for f in domain.get("findings", [])]
    return ResearchReport(
        question=domain.get("question", ""),
        executive_summary=domain.get("executive_summary", ""),
        findings=report_findings,
        evidence=evidence,
        contradictions=domain.get("contradictions", []),
        uncertainties=list(state.record.uncertainties),
        recommendations=domain.get("recommendations", []),
        verification_summary=VerificationSummaryOut(
            passed=passed, score=score, findings=findings or []
        ),
        partial=partial,
    )


def factory() -> GraphSpec:
    from domains.research.nodes import _default_verifier

    return GraphSpec(
        name="research",
        version="1.0.0",
        entry="intake",
        nodes=NODES,
        verifier=_default_verifier(),
    )


MANIFEST = DomainManifest(
    name="research",
    version="1.0.0",
    summary="Evidence-grounded research graph with bounded correction loops.",
    input_model=ResearchInput,
    output_model=ResearchReport,
    factory=factory,
    tools=["knowledge_lookup"],
    eval_cases=["basic_question", "thin_evidence"],
)
