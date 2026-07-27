"""End-to-end HTTP test: create -> lease -> complete over the FastAPI surface."""

from __future__ import annotations

import importlib
import os

import pytest

# Point the API's module-level plane at a shared in-memory database before import.
os.environ["DATABASE_URL"] = "sqlite://"

fastapi_testclient = pytest.importorskip("fastapi.testclient")


@pytest.fixture()
def client():
    from control_plane import api

    importlib.reload(api)  # rebuild the plane against the in-memory DB
    return fastapi_testclient.TestClient(api.app)


def _spec():
    return {
        "name": "api-run",
        "nodes": [
            {"key": "root", "type": "seed", "input": {"q": "x"}},
            {
                "key": "leaf",
                "type": "work",
                "depends_on": ["root"],
                "verifier": {"type": "non_empty"},
            },
        ],
    }


def test_create_lease_complete_flow(client):
    created = client.post("/v1/runs", json=_spec())
    assert created.status_code == 201
    run_id = created.json()["id"]

    leased = client.post(
        f"/v1/runs/{run_id}/lease",
        json={"limit": 8},
        headers={"x-worker-id": "worker-1"},
    )
    assert leased.status_code == 200
    keys = [n["key"] for n in leased.json()["leased"]]
    assert keys == ["root"]

    done = client.post(
        f"/v1/runs/{run_id}/nodes/root/complete",
        json={"output": {"value": "seeded"}, "evidence": {"source": "test"}},
        headers={"x-worker-id": "worker-1"},
    )
    assert done.status_code == 200
    assert done.json()["verified"] is True

    # The dependent is now ready and carries the upstream output.
    leased2 = client.post(
        f"/v1/runs/{run_id}/lease",
        json={"limit": 8},
        headers={"x-worker-id": "worker-1"},
    ).json()["leased"]
    assert leased2[0]["key"] == "leaf"
    assert leased2[0]["upstream"]["root"]["value"] == "seeded"

    client.post(
        f"/v1/runs/{run_id}/nodes/leaf/complete",
        json={"output": {"value": "worked"}},
        headers={"x-worker-id": "worker-1"},
    )
    final = client.get(f"/v1/runs/{run_id}").json()
    assert final["status"] == "succeeded"


def test_invalid_spec_returns_422(client):
    bad = {"nodes": [{"key": "a", "type": "work", "depends_on": ["missing"]}]}
    resp = client.post("/v1/runs", json=bad)
    assert resp.status_code == 422


def test_complete_requires_worker_header(client):
    run_id = client.post("/v1/runs", json=_spec()).json()["id"]
    resp = client.post(
        f"/v1/runs/{run_id}/nodes/root/complete",
        json={"output": {"value": "x"}},
    )
    assert resp.status_code == 400


def test_events_are_recorded(client):
    run_id = client.post("/v1/runs", json=_spec()).json()["id"]
    events = client.get(f"/v1/runs/{run_id}/events").json()["events"]
    assert any(e["type"] == "run_created" for e in events)
