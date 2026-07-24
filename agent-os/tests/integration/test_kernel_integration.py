"""Integration tests exercising the kernel against a real (SQLite) database."""

import pytest
from agent_os.errors import ConcurrencyConflict
from agent_os.runtime.kernel import CreateRunRequest
from agent_os.runtime.status import RunStatus
from persistence.database import session_scope
from persistence.repositories.misc import CheckpointRepository, EventRepository
from persistence.repositories.runs import RunRepository


async def test_checkpoints_written_per_node(kernel):
    rid = await kernel.create_run(
        CreateRunRequest(
            graph="research", tenant_id="t1", input={"question": "checkpoints and recovery"}
        )
    )
    await kernel.execute_run(rid)
    async with session_scope() as s:
        cps = await CheckpointRepository(s).list_for_run(rid)
    # One per node plus the initial checkpoint.
    assert len(cps) >= 8
    assert [c.seq for c in cps] == sorted(c.seq for c in cps)


async def test_event_persistence_and_ordering(kernel):
    rid = await kernel.create_run(
        CreateRunRequest(graph="research", tenant_id="t1", input={"question": "budget"})
    )
    await kernel.execute_run(rid)
    async with session_scope() as s:
        events = await EventRepository(s).list_for_run(rid)
    types = [e.type for e in events]
    assert types[0] == "run.created"
    assert "run.completed" in types
    assert "checkpoint.saved" in types
    assert [e.seq for e in events] == sorted(e.seq for e in events)


async def test_optimistic_concurrency_conflict(kernel):
    rid = await kernel.create_run(
        CreateRunRequest(graph="research", tenant_id="t1", input={"question": "conflict test"})
    )
    # Two concurrent loads of the same run; both try to update the stale version.
    async with session_scope() as s1:
        repo1 = RunRepository(s1)
        run_a = await repo1.get(rid)
        async with session_scope() as s2:
            repo2 = RunRepository(s2)
            run_b = await repo2.get(rid)
            await repo2.update_optimistic(run_b, {"status": run_b.status})
        with pytest.raises(ConcurrencyConflict):
            await repo1.update_optimistic(run_a, {"status": run_a.status})


async def test_graph_execution_completes(kernel):
    rid = await kernel.create_run(
        CreateRunRequest(
            graph="research", tenant_id="t1", input={"question": "approval and budget"}
        )
    )
    status = await kernel.execute_run(rid)
    assert status == RunStatus.COMPLETED
    async with session_scope() as s:
        run = await RunRepository(s).get(rid)
    assert run.output["verification_summary"]["passed"] in (True, False)
    assert run.budget["usage"]["model_calls"] > 0


async def test_approval_persistence(kernel):
    oid = await kernel.create_run(
        CreateRunRequest(
            graph="operations",
            tenant_id="t1",
            actor="op",
            input={"operation": "deploy", "target": "svc://x"},
        )
    )
    await kernel.execute_run(oid)
    async with session_scope() as s:
        from persistence.repositories.misc import ApprovalRepository

        pending = await ApprovalRepository(s).pending_for_run(oid)
    assert pending is not None
    assert pending.status == "pending"
    assert pending.tool_name == "simulated_operation"
