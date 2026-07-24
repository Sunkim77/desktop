"""End-to-end tests through the FastAPI surface and the kernel."""

import pytest
from agent_os.runtime.kernel import CreateRunRequest
from agent_os.runtime.status import RunStatus
from fastapi.testclient import TestClient
from persistence.database import session_scope
from persistence.repositories.runs import RunRepository


@pytest.fixture
def client(db):
    from apps.api.main import create_app

    with TestClient(create_app()) as c:
        yield c


def test_research_run_completes_via_api(client):
    r = client.post(
        "/v1/runs",
        json={
            "graph": "research",
            "input": {"question": "How do durable checkpoints enable recovery?"},
        },
    )
    assert r.status_code == 201
    body = r.json()
    assert body["status"] == "completed"
    assert body["output"]["findings"]
    assert all(f["evidence_ids"] for f in body["output"]["findings"])

    events = client.get(f"/v1/runs/{body['id']}/events").json()
    types = {e["type"] for e in events}
    assert {"run.created", "run.started", "run.completed", "verification.completed"} <= types


def test_operations_pause_and_resume_via_api(client):
    r = client.post(
        "/v1/runs",
        json={
            "graph": "operations",
            "input": {"operation": "rotate_key", "target": "svc://payments"},
        },
    )
    assert r.json()["status"] == "waiting_for_approval"
    oid = r.json()["id"]

    approvals = client.get("/v1/approvals").json()
    assert len(approvals) == 1
    aid = approvals[0]["id"]

    resolved = client.post(f"/v1/approvals/{aid}/approve", json={"approver": "alice"})
    assert resolved.status_code == 200

    run = client.get(f"/v1/runs/{oid}").json()
    assert run["status"] == "completed"
    assert run["output"]["status"] == "succeeded"
    assert run["output"]["approved"] is True
    assert run["output"]["receipt_id"]


def test_duplicate_run_command_does_not_duplicate_side_effect(client):
    payload = {
        "graph": "operations",
        "input": {"operation": "deploy", "target": "svc://api"},
        "idempotency_key": "deploy-001",
    }
    r1 = client.post("/v1/runs", json=payload)
    r2 = client.post("/v1/runs", json=payload)
    # Same idempotency key → same run id (create is idempotent).
    assert r1.json()["id"] == r2.json()["id"]


async def test_budget_exhaustion_controlled(kernel):
    from agent_os.budgets.governor import BudgetLimits

    rid = await kernel.create_run(
        CreateRunRequest(
            graph="research",
            tenant_id="t1",
            input={"question": "a long budget-limited question about checkpoints"},
            budget_limits=BudgetLimits(max_model_calls=1, max_cost_usd=0.0000001),
        )
    )
    status = await kernel.execute_run(rid)
    assert status in (RunStatus.FAILED, RunStatus.COMPLETED)
    async with session_scope() as s:
        run = await RunRepository(s).get(rid)
    # Controlled outcome: an error is recorded or a partial output is produced.
    assert run.error is not None or (run.output and run.output.get("partial"))


async def test_restarted_runtime_resumes_checkpointed_run(kernel, services):
    from agent_os.approvals.service import ApprovalService
    from agent_os.runtime.kernel import Kernel
    from persistence.repositories.misc import ApprovalRepository

    oid = await kernel.create_run(
        CreateRunRequest(
            graph="operations",
            tenant_id="t1",
            actor="op",
            input={"operation": "migrate", "target": "svc://db"},
        )
    )
    await kernel.execute_run(oid)  # pauses for approval + checkpoints

    # Simulate a full restart: brand-new services + kernel, same database.
    from agent_os.runtime.services import RuntimeServices

    fresh_kernel = Kernel(RuntimeServices.build(services.settings))
    async with session_scope() as s:
        aid = (await ApprovalRepository(s).pending_for_run(oid)).id
        await ApprovalService(s).approve(aid, "op", "t1")
    status = await fresh_kernel.resume_run(oid)
    assert status == RunStatus.COMPLETED
