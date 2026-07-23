"""End-to-end API tests via FastAPI TestClient."""

from __future__ import annotations


def test_health(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["mock_llm"] is True


def test_create_low_risk_run_completes(client):
    resp = client.post(
        "/v1/runs",
        json={"objective": "Write a blog post", "department": "marketing", "risk_level": "low"},
    )
    assert resp.status_code == 201, resp.text
    run = resp.json()
    assert run["status"] == "completed"
    assert run["result"]
    assert run["events"]  # audit trail present


def test_create_medium_risk_run_pauses_then_approves(client):
    resp = client.post(
        "/v1/runs",
        json={"objective": "Sign a partnership", "department": "sales", "risk_level": "medium"},
    )
    assert resp.status_code == 201
    run = resp.json()
    assert run["status"] == "awaiting_approval"
    run_id = run["id"]

    approve = client.post(
        f"/v1/runs/{run_id}/approve",
        json={"approved": True, "comment": "Approved by founder"},
    )
    assert approve.status_code == 200
    assert approve.json()["status"] == "completed"


def test_approve_when_not_awaiting_returns_409(client):
    resp = client.post(
        "/v1/runs",
        json={"objective": "Quick note", "department": "operations", "risk_level": "low"},
    )
    run_id = resp.json()["id"]
    approve = client.post(f"/v1/runs/{run_id}/approve", json={"approved": True})
    assert approve.status_code == 409


def test_get_run_and_audit(client):
    resp = client.post(
        "/v1/runs",
        json={"objective": "Draft a policy", "department": "legal", "risk_level": "low"},
    )
    # 'legal' is not a valid department -> validation error.
    assert resp.status_code == 422

    resp = client.post(
        "/v1/runs",
        json={"objective": "Draft a policy", "department": "operations", "risk_level": "low"},
    )
    run_id = resp.json()["id"]

    got = client.get(f"/v1/runs/{run_id}")
    assert got.status_code == 200
    assert got.json()["id"] == run_id

    audit = client.get(f"/v1/runs/{run_id}/audit")
    assert audit.status_code == 200
    kinds = [e["kind"] for e in audit.json()]
    assert "run.created" in kinds
    assert "run.completed" in kinds


def test_unknown_run_returns_404(client):
    assert client.get("/v1/runs/does-not-exist").status_code == 404


def test_memory_roundtrip(client):
    add = client.post(
        "/v1/memory",
        json={"content": "Our brand voice is concise and technical.", "namespace": "brand"},
    )
    assert add.status_code == 201

    search = client.get("/v1/memory/search", params={"q": "brand voice technical"})
    assert search.status_code == 200
    results = search.json()
    assert any("brand voice" in r["content"] for r in results)


def test_list_runs(client):
    for i in range(3):
        client.post(
            "/v1/runs",
            json={"objective": f"Task {i}", "department": "operations", "risk_level": "low"},
        )
    listing = client.get("/v1/runs")
    assert listing.status_code == 200
    assert len(listing.json()) >= 3
