"""Tests for shared company memory and audit log."""

from __future__ import annotations

from company_os import audit, memory
from company_os.models import Run


def test_remember_and_search(session):
    memory.remember(session, "The Q3 launch target is 500 signups.", namespace="goals")
    memory.remember(session, "Support SLA is 24 hours for paid tiers.", namespace="support")

    results = memory.search(session, "launch signups target")
    assert results
    assert "500 signups" in results[0].content


def test_search_scoped_by_namespace(session):
    memory.remember(session, "internal note about pricing", namespace="finance")
    memory.remember(session, "pricing appears in marketing copy", namespace="marketing")

    finance_only = memory.search(session, "pricing", namespace="finance")
    assert all(i.namespace == "finance" for i in finance_only)


def test_search_empty_query_returns_recent(session):
    memory.remember(session, "first")
    memory.remember(session, "second")
    results = memory.search(session, "!!")  # no usable tokens
    assert len(results) >= 2


def test_audit_is_append_only_and_ordered(session):
    run = Run(objective="x", department="operations", risk_level="low")
    session.add(run)
    session.flush()

    audit.record(session, "a", "first", run_id=run.id)
    audit.record(session, "b", "second", run_id=run.id)
    events = audit.for_run(session, run.id)
    assert [e.kind for e in events] == ["a", "b"]
