"""Fan-out: one completed node makes all of its dependents ready at once."""

from __future__ import annotations

from control_plane.models import NodeStatus


def _status(run, key):
    return next(n.status for n in run.nodes if n.key == key)


def test_root_starts_ready_and_dependents_blocked(plane, diamond_spec):
    run = plane.create_run(diamond_spec)
    assert _status(run, "topic") == NodeStatus.ready.value
    for key in ("a", "b", "c", "join"):
        assert _status(run, key) == NodeStatus.blocked.value


def test_completing_root_fans_out_to_all_dependents(plane, diamond_spec):
    run = plane.create_run(diamond_spec)
    run_id = run.id

    leased = plane.lease(run_id, "w1", limit=8)
    assert [n.key for n in leased] == ["topic"]

    plane.complete(run_id, "topic", "w1", output={"value": "root"})

    run = plane.get_run(run_id)
    # All three parallel branches become ready in a single readiness pass.
    for key in ("a", "b", "c"):
        assert _status(run, key) == NodeStatus.ready.value
    # The convergence node stays blocked until its three upstreams finish.
    assert _status(run, "join") == NodeStatus.blocked.value


def test_fanned_out_nodes_lease_together(plane, diamond_spec):
    run = plane.create_run(diamond_spec)
    run_id = run.id
    plane.lease(run_id, "w1", limit=1)
    plane.complete(run_id, "topic", "w1", output={"value": "root"})

    leased = plane.lease(run_id, "w1", limit=8)
    assert sorted(n.key for n in leased) == ["a", "b", "c"]
    # Each dependent receives the verified upstream output.
    for node in leased:
        assert node.upstream["topic"]["value"] == "root"
