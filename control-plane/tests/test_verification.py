"""Verification gates are deterministic and owned by the plane, not the worker."""

from __future__ import annotations

from control_plane.verification import verify


def test_non_empty_passes_and_fails():
    assert verify({"type": "non_empty"}, {"value": "x"}).ok
    assert not verify({"type": "non_empty"}, {"value": ""}).ok
    assert not verify({"type": "non_empty"}, {}).ok


def test_contains():
    v = {"type": "contains", "params": {"field": "value", "substring": "ok"}}
    assert verify(v, {"value": "all ok here"}).ok
    assert not verify(v, {"value": "nope"}).ok


def test_has_keys():
    v = {"type": "has_keys", "params": {"keys": ["a", "b"]}}
    assert verify(v, {"a": 1, "b": 2}).ok
    assert not verify(v, {"a": 1}).ok


def test_no_verifier_passes():
    assert verify(None, {}).ok


def test_unknown_verifier_fails_closed():
    result = verify({"type": "does_not_exist"}, {"value": "x"})
    assert not result.ok
    assert "unknown" in result.reason


def test_failed_verification_blocks_node_completion(plane):
    spec = {
        "nodes": [
            {
                "key": "n",
                "type": "work",
                "verifier": {"type": "contains", "params": {"substring": "GOOD"}},
                "max_retries": 0,
            }
        ]
    }
    run = plane.create_run(spec)
    run_id = run.id
    plane.lease(run_id, "w1", limit=1)

    result = plane.complete(run_id, "n", "w1", output={"value": "BAD"})
    assert result.verified is False
    assert result.node_status == "failed"
    # A verification failure with no retries fails the whole run.
    assert result.run_status == "failed"


def test_passing_verification_stores_artifact_and_succeeds(plane):
    spec = {
        "nodes": [
            {
                "key": "n",
                "type": "work",
                "verifier": {"type": "non_empty"},
            }
        ]
    }
    run = plane.create_run(spec)
    run_id = run.id
    plane.lease(run_id, "w1", limit=1)
    result = plane.complete(run_id, "n", "w1", output={"value": "done"})
    assert result.verified is True
    assert result.run_status == "succeeded"
