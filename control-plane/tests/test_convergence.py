"""Convergence: a node with several upstreams runs only after the last finishes,
and it receives every upstream's verified output."""

from __future__ import annotations

from control_plane.models import NodeStatus
from control_plane.worker import run_worker


def _status(run, key):
    return next(n.status for n in run.nodes if n.key == key)


def test_join_waits_for_all_upstreams(plane, diamond_spec):
    run = plane.create_run(diamond_spec)
    run_id = run.id

    plane.lease(run_id, "w1", limit=1)
    plane.complete(run_id, "topic", "w1", output={"value": "root"})
    plane.lease(run_id, "w1", limit=8)

    # Finish two of the three branches; join must remain blocked.
    plane.complete(run_id, "a", "w1", output={"value": "A"})
    plane.complete(run_id, "b", "w1", output={"value": "B"})
    assert _status(plane.get_run(run_id), "join") == NodeStatus.blocked.value

    # Finishing the last branch releases join.
    plane.complete(run_id, "c", "w1", output={"value": "C"})
    assert _status(plane.get_run(run_id), "join") == NodeStatus.ready.value


def test_join_receives_all_upstream_outputs(plane, diamond_spec):
    run = plane.create_run(diamond_spec)
    run_id = run.id
    plane.lease(run_id, "w1", limit=1)
    plane.complete(run_id, "topic", "w1", output={"value": "root"})
    plane.lease(run_id, "w1", limit=8)
    plane.complete(run_id, "a", "w1", output={"value": "A"})
    plane.complete(run_id, "b", "w1", output={"value": "B"})
    plane.complete(run_id, "c", "w1", output={"value": "C"})

    leased = plane.lease(run_id, "w1", limit=8)
    assert [n.key for n in leased] == ["join"]
    upstream = leased[0].upstream
    assert set(upstream) == {"a", "b", "c"}
    assert {v["value"] for v in upstream.values()} == {"A", "B", "C"}


def test_worker_drives_full_run_to_success(plane, diamond_spec):
    run = plane.create_run(diamond_spec)
    report = run_worker(plane, run.id)
    assert report.run_status == "succeeded"
    final = plane.get_run(run.id)
    assert all(n.status == NodeStatus.succeeded.value for n in final.nodes)
