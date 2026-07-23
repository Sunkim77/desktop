"""Tests for the workflow engine, agents, and approval gate."""

from __future__ import annotations

from company_os.agents import CEOAgent, ReviewerAgent, get_specialist
from company_os.constants import RunStatus
from company_os.llm import get_llm_client
from company_os.models import Run
from company_os.workflow import WorkflowEngine


def _make_run(session, *, risk="medium", department="marketing", objective="Launch a product"):
    run = Run(objective=objective, department=department, risk_level=risk)
    session.add(run)
    session.flush()
    return run


def test_low_risk_run_completes_without_human_gate(session):
    run = _make_run(session, risk="low")
    engine = WorkflowEngine(session)
    engine.start(run)
    assert run.status == RunStatus.COMPLETED.value
    assert run.result
    # Plan, specialist, review, finalize steps all recorded.
    roles = [s.role for s in run.steps]
    assert "ceo" in roles
    assert "legal-review" in roles
    assert "finalizer" in roles


def test_medium_risk_pauses_for_approval(session):
    run = _make_run(session, risk="medium")
    engine = WorkflowEngine(session)
    engine.start(run)
    assert run.status == RunStatus.AWAITING_APPROVAL.value
    assert run.result is None


def test_approval_resumes_and_completes(session):
    run = _make_run(session, risk="high")
    engine = WorkflowEngine(session)
    engine.start(run)
    assert run.status == RunStatus.AWAITING_APPROVAL.value

    engine.resume_after_approval(run, approved=True, comment="ok")
    assert run.status == RunStatus.COMPLETED.value
    assert run.result


def test_rejection_marks_run_rejected(session):
    run = _make_run(session, risk="high")
    engine = WorkflowEngine(session)
    engine.start(run)
    engine.resume_after_approval(run, approved=False, comment="no")
    assert run.status == RunStatus.REJECTED.value
    assert run.result is None


def test_ceo_reroutes_to_valid_department(session):
    run = _make_run(session, department="marketing")
    engine = WorkflowEngine(session)
    engine.start(run)
    valid = {"research", "marketing", "sales", "finance", "operations", "engineering", "support"}
    assert run.department in valid


def test_ceo_plan_is_deterministic():
    llm = get_llm_client()
    ceo = CEOAgent(llm)
    p1 = ceo.plan("Grow revenue", requested_department="sales")
    p2 = ceo.plan("Grow revenue", requested_department="sales")
    assert p1.to_dict() == p2.to_dict()
    assert p1.assigned_department == "sales"
    assert p1.steps


def test_reviewer_returns_structured_verdict():
    llm = get_llm_client()
    reviewer = ReviewerAgent(llm)
    verdict = reviewer.review("Ship feature", "A draft deliverable.")
    assert verdict.recommendation in {"approve", "revise", "reject"}
    assert isinstance(verdict.requires_human_approval, bool)
    assert 0.0 <= verdict.confidence <= 1.0


def test_specialist_lookup_rejects_unknown_department():
    llm = get_llm_client()
    try:
        get_specialist("astrology", llm)
    except ValueError as exc:
        assert "Unknown department" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("expected ValueError")


def test_resume_requires_awaiting_status(session):
    run = _make_run(session, risk="low")
    engine = WorkflowEngine(session)
    engine.start(run)  # completes (low risk)
    try:
        engine.resume_after_approval(run, approved=True, comment="late")
    except ValueError as exc:
        assert "not awaiting approval" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("expected ValueError")
