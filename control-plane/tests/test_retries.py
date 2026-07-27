"""Retries and budgets: the plane reschedules failed work up to the per-node
retry limit, bounded by the run-level attempt budget, and leases are reclaimable
after they expire."""

from __future__ import annotations

import time

from control_plane.models import NodeStatus
from control_plane.service import LeaseError
from tests.conftest import make_plane

import pytest


def _single_node_spec(max_retries: int, attempt_budget: int = 64) -> dict:
    return {
        "attempt_budget": attempt_budget,
        "nodes": [
            {
                "key": "n",
                "type": "work",
                "verifier": {"type": "contains", "params": {"substring": "GOOD"}},
                "max_retries": max_retries,
            }
        ],
    }


def test_node_retries_then_succeeds(plane):
    run = plane.create_run(_single_node_spec(max_retries=2))
    run_id = run.id

    # First attempt fails verification and is rescheduled.
    plane.lease(run_id, "w1", limit=1)
    result = plane.complete(run_id, "n", "w1", output={"value": "BAD"})
    assert result.retry_scheduled is True
    assert result.run_status == "running"
    assert _node(plane, run_id, "n").status == NodeStatus.ready.value
    assert _node(plane, run_id, "n").retries_used == 1

    # Second attempt succeeds.
    lease = plane.lease(run_id, "w1", limit=1)
    assert lease[0].attempt_number == 2
    result = plane.complete(run_id, "n", "w1", output={"value": "GOOD result"})
    assert result.verified is True
    assert result.run_status == "succeeded"


def test_node_fails_after_exhausting_retries(plane):
    run = plane.create_run(_single_node_spec(max_retries=1))
    run_id = run.id

    plane.lease(run_id, "w1", limit=1)
    r1 = plane.complete(run_id, "n", "w1", output={"value": "BAD"})
    assert r1.retry_scheduled is True

    plane.lease(run_id, "w1", limit=1)
    r2 = plane.complete(run_id, "n", "w1", output={"value": "STILL BAD"})
    assert r2.retry_scheduled is False
    assert r2.node_status == "failed"
    assert r2.run_status == "failed"


def test_run_attempt_budget_caps_total_retries(plane):
    # Per-node retries would allow many, but the run budget allows only one retry.
    run = plane.create_run(_single_node_spec(max_retries=10, attempt_budget=1))
    run_id = run.id

    plane.lease(run_id, "w1", limit=1)
    r1 = plane.complete(run_id, "n", "w1", output={"value": "BAD"})
    assert r1.retry_scheduled is True  # consumes the single budget unit

    plane.lease(run_id, "w1", limit=1)
    r2 = plane.complete(run_id, "n", "w1", output={"value": "BAD"})
    # Budget exhausted: no further retry despite per-node retries remaining.
    assert r2.retry_scheduled is False
    assert r2.run_status == "failed"
    assert plane.get_run(run_id).attempts_used == 1


def test_explicit_fail_is_retried(plane):
    run = plane.create_run(_single_node_spec(max_retries=1))
    run_id = run.id
    plane.lease(run_id, "w1", limit=1)
    result = plane.fail(run_id, "n", "w1", error="executor crashed")
    assert result.retry_scheduled is True
    assert _node(plane, run_id, "n").status == NodeStatus.ready.value


def test_completing_without_lease_is_rejected(plane):
    run = plane.create_run(_single_node_spec(max_retries=1))
    run_id = run.id
    # Node is ready but not leased.
    with pytest.raises(LeaseError):
        plane.complete(run_id, "n", "w1", output={"value": "GOOD"})


def test_completing_with_wrong_worker_is_rejected(plane):
    run = plane.create_run(_single_node_spec(max_retries=1))
    run_id = run.id
    plane.lease(run_id, "w1", limit=1)
    with pytest.raises(LeaseError):
        plane.complete(run_id, "n", "w2", output={"value": "GOOD"})


def test_expired_lease_is_reclaimable_by_another_worker():
    plane = make_plane(lease_ttl_seconds=1)
    run = plane.create_run(_single_node_spec(max_retries=1))
    run_id = run.id

    first = plane.lease(run_id, "w1", limit=1)
    assert first and first[0].key == "n"

    # While w1 holds a live lease, w2 gets nothing.
    assert plane.lease(run_id, "w2", limit=1) == []

    time.sleep(1.1)  # let the lease expire

    reclaimed = plane.lease(run_id, "w2", limit=1)
    assert reclaimed and reclaimed[0].key == "n"

    # w1's now-stale completion is rejected; w2 owns the node.
    with pytest.raises(LeaseError):
        plane.complete(run_id, "n", "w1", output={"value": "GOOD"})
    ok = plane.complete(run_id, "n", "w2", output={"value": "GOOD"})
    assert ok.verified is True


def _node(plane, run_id, key):
    run = plane.get_run(run_id)
    return next(n for n in run.nodes if n.key == key)
