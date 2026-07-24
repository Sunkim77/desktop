"""Resilience tests: timeouts, tool failure, crash-atomicity, lease expiry,
duplicate delivery, checkpoint migration, and telemetry-failure isolation.
"""

import pytest
from agent_os.errors import ProviderUnavailableError
from agent_os.models.base import ModelRequest
from agent_os.models.mock import MockProvider
from agent_os.models.router import ModelRouter
from agent_os.runtime.kernel import CreateRunRequest
from agent_os.runtime.queue import DBJobQueue
from agent_os.runtime.status import RunStatus
from persistence.database import session_scope
from persistence.repositories.runs import RunRepository


# 1) Model call timeout / failure → router falls back to a healthy provider.
class _FailingProvider(MockProvider):
    name = "failing"

    async def generate(self, request, model):
        from agent_os.errors import ModelTimeoutError

        raise ModelTimeoutError("simulated timeout")


async def test_model_failure_falls_back():
    router = ModelRouter(
        providers={"failing": _FailingProvider(), "mock": MockProvider()},
        fallback_order=["failing", "mock"],
    )
    resp = await router.generate(ModelRequest(prompt="hi"))
    assert resp.provider == "mock"
    assert resp.retry_count >= 1


async def test_all_providers_fail_raises():
    router = ModelRouter(providers={"failing": _FailingProvider()}, fallback_order=["failing"])
    with pytest.raises(ProviderUnavailableError):
        await router.generate(ModelRequest(prompt="hi"))


# 2) Tool failure surfaces a classified error and is recorded (not swallowed).
async def test_tool_failure_is_classified(kernel, services):
    from agent_os.errors import ToolExecutionError
    from agent_os.policy.base import RiskLevel, SideEffectClass
    from agent_os.tools.base import RetryPolicy, Tool, ToolMeta
    from pydantic import BaseModel

    class _In(BaseModel):
        pass

    class _Out(BaseModel):
        pass

    class BoomTool(Tool):
        meta = ToolMeta(
            name="boom",
            version="1.0.0",
            description="always fails",
            side_effect_class=SideEffectClass.READ_ONLY,
            risk_level=RiskLevel.LOW,
            retry_policy=RetryPolicy(max_attempts=1),
        )
        InputModel = _In
        OutputModel = _Out

        async def execute(self, args, *, context):
            raise RuntimeError("boom")

    services.tools.register(BoomTool())
    # Drive a tool call through a runner directly.
    from agent_os.budgets.governor import BudgetState
    from agent_os.graphs.executor import NodeContext
    from agent_os.observability.events import EventEmitter
    from agent_os.tools.runner import ToolRunner

    async with session_scope() as s:
        from agent_os.artifacts.service import ArtifactService

        runner = ToolRunner(
            services.tools,
            services.policy,
            s,
            ArtifactService(services.artifact_store, s),
            {"ops:execute"},
        )
        ctx = NodeContext(
            run_id="r",
            tenant_id="t",
            actor="a",
            graph="g",
            graph_version="1.0.0",
            thread_id=None,
            trace_id="tr",
            node="n",
            emitter=EventEmitter([]),
            router=services.router,
            tool_runner=runner,
            budget=BudgetState(),
        )
        with pytest.raises(ToolExecutionError):
            await runner.run(ctx=ctx, name="boom", arguments={})


# 3) Crash after side effect but before checkpoint → atomic rollback (no receipt).
async def test_crash_after_side_effect_rolls_back(kernel, monkeypatch):
    import domains.operations.nodes as opnodes
    from agent_os.approvals.service import ApprovalService
    from persistence.repositories.misc import ApprovalRepository

    original_execute = opnodes.execute

    async def crashing_execute(ctx, state):
        await original_execute(ctx, state)  # runs the tool within the node txn
        raise RuntimeError("crash before checkpoint commit")

    opnodes.NODES["execute"] = crashing_execute
    try:
        oid = await kernel.create_run(
            CreateRunRequest(
                graph="operations",
                tenant_id="t1",
                actor="op",
                input={"operation": "rotate", "target": "svc://x"},
            )
        )
        await kernel.execute_run(oid)
        async with session_scope() as s:
            pending = await ApprovalRepository(s).pending_for_run(oid)
            aid = pending.id
        async with session_scope() as s:
            await ApprovalService(s).approve(aid, "op", "t1")
        status = await kernel.resume_run(oid)
        assert status == RunStatus.FAILED
        # No tool_execution committed → side effect did not persist.
        from persistence.models.core import ToolExecution
        from sqlalchemy import func, select

        async with session_scope() as s:
            n = (
                await s.execute(
                    select(func.count())
                    .select_from(ToolExecution)
                    .where(ToolExecution.run_id == oid, ToolExecution.status == "completed")
                )
            ).scalar_one()
        assert n == 0
    finally:
        opnodes.NODES["execute"] = original_execute


# 4) Worker lease expiry re-delivers the job.
async def test_lease_expiry_redelivery(db):
    q = DBJobQueue()
    await q.enqueue("run-x")
    lease = await q.lease("w1", lease_seconds=0)
    assert lease is not None
    assert await q.recover_abandoned() == 1
    assert (await q.lease("w2", lease_seconds=30)) is not None


# 5) Duplicate job delivery does not duplicate the side effect.
async def test_duplicate_delivery_idempotent(kernel):
    from agent_os.approvals.service import ApprovalService
    from persistence.repositories.misc import ApprovalRepository

    oid = await kernel.create_run(
        CreateRunRequest(
            graph="operations",
            tenant_id="t1",
            actor="op",
            input={"operation": "charge", "target": "svc://billing"},
        )
    )
    await kernel.execute_run(oid)
    async with session_scope() as s:
        aid = (await ApprovalRepository(s).pending_for_run(oid)).id
    async with session_scope() as s:
        await ApprovalService(s).approve(aid, "op", "t1")
    await kernel.resume_run(oid)
    async with session_scope() as s:
        receipt = (await RunRepository(s).get(oid)).output["receipt_id"]
    # Re-deliver (execute again) — terminal, no change.
    await kernel.execute_run(oid)
    async with session_scope() as s:
        assert (await RunRepository(s).get(oid)).output["receipt_id"] == receipt


# 6) An old (v1) checkpoint requires migration and still runs.
async def test_old_checkpoint_migration(kernel):
    rid = await kernel.create_run(
        CreateRunRequest(graph="research", tenant_id="t1", input={"question": "checkpoint"})
    )
    # Downgrade the stored state to schema v1 to force a migration on next step.
    async with session_scope() as s:
        run = await RunRepository(s).get(rid)
        state = dict(run.current_state)
        state["schema_version"] = 1
        state.setdefault("record", {})
        await RunRepository(s).update_optimistic(run, {"current_state": state})
    status = await kernel.execute_run(rid)
    assert status == RunStatus.COMPLETED


# 7) Telemetry / event-sink failure does not corrupt the workflow.
async def test_event_sink_failure_isolated():
    from agent_os.observability.events import Event, EventEmitter, EventType

    class ExplodingSink:
        async def emit(self, event):
            raise RuntimeError("telemetry down")

    emitter = EventEmitter([ExplodingSink()])
    # Must not raise despite the sink failing.
    await emitter.emit(Event(type=EventType.RUN_STARTED, run_id="r"))
