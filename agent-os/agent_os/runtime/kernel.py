"""The runtime kernel. Domain-agnostic: no prompts, no business logic.

Owns run lifecycle, checkpoint persistence, pause/resume, cancellation, bounded
retries with exponential backoff, idempotency, deadlines, approval pauses, event
emission, final result persistence, and recoverable/terminal failure handling.

Durability guarantee: a node's tool executions, its emitted events, and the
checkpoint that advances the cursor all commit in ONE transaction. So a crash
after a side effect but before the checkpoint rolls back atomically — the side
effect is not double-applied on recovery (idempotency keys cover the rest).
"""

from __future__ import annotations

import asyncio
import contextlib
from dataclasses import dataclass
from typing import Any

from persistence.database import session_scope
from persistence.models.core import Run
from persistence.repositories.misc import ApprovalRepository, CheckpointRepository
from persistence.repositories.runs import RunRepository

from agent_os.budgets.governor import BudgetGovernor, BudgetLimits, BudgetState
from agent_os.errors import (
    AgentOSError,
    ApprovalRequiredError,
    BudgetExhaustedError,
    CancelledError,
    ErrorClass,
    PolicyDeniedError,
    RetryableError,
    ValidationError,
)
from agent_os.graphs.contract import END
from agent_os.graphs.executor import ApprovalSpec, NodeContext
from agent_os.observability.clock import new_id, utcnow
from agent_os.observability.events import EventType
from agent_os.observability.logging import get_logger
from agent_os.runtime.event_sink import make_emitter
from agent_os.runtime.services import RuntimeServices
from agent_os.runtime.status import RunStatus, assert_transition, is_terminal
from agent_os.security import ROLE_PERMISSIONS
from agent_os.state.migrations import migrate_state
from agent_os.state.schema import RunState
from agent_os.tools.runner import ToolRunner

_log = get_logger("kernel")


class _NodeError(Exception):
    """Internal wrapper carrying a node's raised exception out of its (rolled-back)
    transaction so the kernel can classify and record it in a clean transaction."""

    def __init__(self, exc: Exception) -> None:
        super().__init__(str(exc))
        self.exc = exc


@dataclass
class CreateRunRequest:
    graph: str
    graph_version: str | None = None
    tenant_id: str = "default"
    actor: str = "dev-user"
    thread_id: str | None = None
    input: dict[str, Any] | None = None
    idempotency_key: str | None = None
    budget_limits: BudgetLimits | None = None
    deadline_seconds: float | None = None
    permissions: set[str] | None = None


class Kernel:
    def __init__(self, services: RuntimeServices) -> None:
        self.services = services
        self.governor = BudgetGovernor()

    # -- run creation ------------------------------------------------------

    async def create_run(self, req: CreateRunRequest) -> str:
        manifest = self.services.registry.get(req.graph, req.graph_version)
        # Validate & normalize input against the domain input model.
        raw_input = req.input or {}
        try:
            validated = manifest.input_model.model_validate(raw_input)
        except Exception as exc:
            raise ValidationError(f"Invalid input for graph '{req.graph}': {exc}") from exc

        async with session_scope() as session:
            runs = RunRepository(session)
            if req.idempotency_key:
                existing = await runs.find_by_idempotency(req.tenant_id, req.idempotency_key)
                if existing is not None:
                    return existing.id  # idempotent create

            spec = manifest.build()
            limits = req.budget_limits or BudgetLimits()
            budget = BudgetState(limits=limits)
            from datetime import timedelta

            deadline_at = (
                utcnow() + timedelta(seconds=req.deadline_seconds) if req.deadline_seconds else None
            )
            run = await runs.create(
                id=new_id(),
                tenant_id=req.tenant_id,
                graph=manifest.name,
                graph_version=manifest.version,
                thread_id=req.thread_id,
                actor=req.actor,
                status=RunStatus.CREATED.value,
                state_schema_version=manifest.state_schema_version,
                checkpoint_version=manifest.checkpoint_version,
                checkpoint_seq=0,
                input=validated.model_dump(mode="json"),
                current_state={},
                budget=budget.model_dump(mode="json"),
                idempotency_key=req.idempotency_key,
                trace_id=new_id(),
                deadline_at=deadline_at,
            )
            state = RunState(
                schema_version=manifest.state_schema_version,
                run_id=run.id,
                tenant_id=run.tenant_id,
                graph=run.graph,
                graph_version=run.graph_version,
                thread_id=run.thread_id,
                cursor=spec.entry,
                domain={"input": validated.model_dump(mode="json")},
            )
            run.current_state = state.to_json()
            await CheckpointRepository(session).save(
                run_id=run.id,
                seq=0,
                node=spec.entry,
                status=RunStatus.CREATED.value,
                state_schema_version=manifest.state_schema_version,
                checkpoint_version=manifest.checkpoint_version,
                state=state.to_json(),
            )
            emitter = make_emitter(session)
            await emitter.emit_type(
                EventType.RUN_CREATED,
                run_id=run.id,
                tenant_id=run.tenant_id,
                graph=run.graph,
                graph_version=run.graph_version,
                trace_id=run.trace_id,
            )
            await runs.update_optimistic(run, {"current_state": run.current_state})
            return run.id

    # -- run execution -----------------------------------------------------

    async def execute_run(self, run_id: str, *, permissions: set[str] | None = None) -> RunStatus:
        """Drive a run to a stopping point (terminal or waiting_for_approval).
        Idempotent: re-invoking a terminal run is a no-op; a paused run resumes."""
        while True:
            step = await self._execute_one_node(run_id, permissions=permissions)
            if step.stop:
                return step.status
            if step.backoff_seconds > 0:
                await asyncio.sleep(step.backoff_seconds)

    @dataclass
    class _StepResult:
        status: RunStatus
        stop: bool
        backoff_seconds: float = 0.0

    async def _execute_one_node(
        self, run_id: str, *, permissions: set[str] | None
    ) -> Kernel._StepResult:
        """One step = prepare (txn A) → run a single node (txn B, rolls back on
        failure) → handle failure (txn C). Splitting the transactions is what makes
        a node's side effects atomic with its checkpoint: if the node raises, txn B
        rolls back entirely (no half-applied side effect) and the failure is
        recorded separately in txn C."""
        prep = await self._prepare(run_id, permissions)
        if prep.stop or prep.node is None:
            return prep.step  # type: ignore[return-value]
        try:
            return await self._run_node(run_id, prep.node, permissions)
        except _NodeError as ne:
            return await self._handle_failure(run_id, ne.exc)

    # -- phase A: prepare --------------------------------------------------

    @dataclass
    class _Prep:
        stop: bool
        step: Kernel._StepResult | None = None
        node: str | None = None

    async def _prepare(self, run_id: str, permissions: set[str] | None) -> Kernel._Prep:
        async with session_scope() as session:
            runs = RunRepository(session)
            run = await runs.get(run_id)
            status = RunStatus(run.status)

            if is_terminal(status):
                return self._Prep(stop=True, step=self._StepResult(status, stop=True))

            if run.deadline_at and run.deadline_at < utcnow():
                if status != RunStatus.RUNNING:
                    await self._transition(runs, run, RunStatus.RUNNING)
                step = await self._fail(
                    session,
                    runs,
                    run,
                    "deadline_exceeded",
                    ErrorClass.TERMINAL,
                    "Run deadline exceeded",
                )
                return self._Prep(stop=True, step=step)

            manifest = self.services.registry.get(run.graph, run.graph_version)
            spec = manifest.build()
            state_json = migrate_state(dict(run.current_state), manifest.state_schema_version)
            state = RunState.from_json(state_json)

            if status == RunStatus.WAITING_FOR_APPROVAL:
                pending = await ApprovalRepository(session).pending_for_run(run.id)
                if pending is not None:
                    return self._Prep(stop=True, step=self._StepResult(status, stop=True))
                resolved = await self._latest_resolved_approval(session, run.id)
                if resolved is None:
                    return self._Prep(stop=True, step=self._StepResult(status, stop=True))
                state.domain["approval"] = {
                    "status": resolved.status,
                    "approver": resolved.approver,
                }
                await self._transition(runs, run, RunStatus.RUNNING)
                await make_emitter(session).emit_type(
                    EventType.RUN_RESUMED,
                    run_id=run.id,
                    tenant_id=run.tenant_id,
                    checkpoint_seq=run.checkpoint_seq,
                )
            elif status != RunStatus.RUNNING:
                await self._transition(runs, run, RunStatus.RUNNING)
                if status in (RunStatus.CREATED, RunStatus.QUEUED):
                    await make_emitter(session).emit_type(
                        EventType.RUN_STARTED,
                        run_id=run.id,
                        tenant_id=run.tenant_id,
                        graph=run.graph,
                        graph_version=run.graph_version,
                    )

            if state.cursor == END:
                step = await self._complete(session, runs, run, state)
                return self._Prep(stop=True, step=step)

            node_name = state.cursor
            if node_name not in spec.nodes:
                step = await self._fail(
                    session,
                    runs,
                    run,
                    "unknown_node",
                    ErrorClass.TERMINAL,
                    f"Node '{node_name}' not in graph",
                )
                return self._Prep(stop=True, step=step)

            # Persist the (possibly migrated / approval-injected) state so the node
            # transaction reads a consistent, committed starting point.
            await runs.update_optimistic(run, {"current_state": state.to_json()})
            return self._Prep(stop=False, node=node_name)

    # -- phase B: run one node in an isolated transaction ------------------

    async def _run_node(
        self, run_id: str, node_name: str, permissions: set[str] | None
    ) -> Kernel._StepResult:
        async with session_scope() as session:
            runs = RunRepository(session)
            run = await runs.get(run_id)
            manifest = self.services.registry.get(run.graph, run.graph_version)
            spec = manifest.build()
            node_fn = spec.nodes[node_name]
            state = RunState.from_json(dict(run.current_state))
            perms = permissions or self._principal_permissions(run.actor)
            emitter = make_emitter(session)
            budget = BudgetState.model_validate(run.budget)
            tool_runner = ToolRunner(
                registry=self.services.tools,
                policy=self.services.policy,
                session=session,
                artifact_store=self._artifact_service(session, emitter),
                permissions=perms,
                state=state,
            )
            ctx = NodeContext(
                run_id=run.id,
                tenant_id=run.tenant_id,
                actor=run.actor,
                graph=run.graph,
                graph_version=run.graph_version,
                thread_id=run.thread_id,
                trace_id=run.trace_id,
                node=node_name,
                emitter=emitter,
                router=self.services.router,
                tool_runner=tool_runner,
                budget=budget,
                governor=self.governor,
                checkpoint_seq=run.checkpoint_seq,
            )
            await emitter.emit_type(
                EventType.NODE_STARTED,
                run_id=run.id,
                tenant_id=run.tenant_id,
                graph=run.graph,
                node=node_name,
                checkpoint_seq=run.checkpoint_seq,
            )
            try:
                result = await node_fn(ctx, state)
            except Exception as exc:
                await session.rollback()
                raise _NodeError(exc) from exc

            run.budget = ctx.budget.model_dump(mode="json")
            if result.pause is not None:
                return await self._pause_for_approval(
                    session, runs, run, state, result.pause, node_name
                )

            state.cursor = result.next or END
            new_seq = run.checkpoint_seq + 1
            await CheckpointRepository(session).save(
                run_id=run.id,
                seq=new_seq,
                node=node_name,
                status=RunStatus.RUNNING.value,
                state_schema_version=manifest.state_schema_version,
                checkpoint_version=manifest.checkpoint_version,
                state=state.to_json(),
            )
            await emitter.emit_type(
                EventType.NODE_COMPLETED,
                run_id=run.id,
                tenant_id=run.tenant_id,
                graph=run.graph,
                node=node_name,
                checkpoint_seq=new_seq,
            )
            await emitter.emit_type(
                EventType.CHECKPOINT_SAVED,
                run_id=run.id,
                node=node_name,
                checkpoint_seq=new_seq,
            )
            await runs.update_optimistic(
                run,
                {"current_state": state.to_json(), "checkpoint_seq": new_seq, "budget": run.budget},
            )
            if state.cursor == END:
                return await self._complete(session, runs, run, state)
            return self._StepResult(RunStatus.RUNNING, stop=False)

    # -- phase C: classify + record failure in a clean transaction --------

    async def _handle_failure(self, run_id: str, exc: Exception) -> Kernel._StepResult:
        async with session_scope() as session:
            runs = RunRepository(session)
            run = await runs.get(run_id)
            state = RunState.from_json(dict(run.current_state))
            if isinstance(exc, BudgetExhaustedError):
                return await self._graceful_budget_stop(session, runs, run, state, exc)
            if isinstance(exc, CancelledError):
                return await self._cancel(session, runs, run, exc.message)
            if isinstance(exc, RetryableError) or (
                isinstance(exc, AgentOSError) and exc.error_class == ErrorClass.RETRYABLE
            ):
                return await self._handle_retry(session, runs, run, exc)
            if isinstance(exc, (PolicyDeniedError, ApprovalRequiredError, ValidationError)):
                ec = getattr(exc, "error_class", ErrorClass.TERMINAL)
                return await self._fail(session, runs, run, exc.code, ec, exc.message)
            if isinstance(exc, AgentOSError):
                return await self._fail(session, runs, run, exc.code, exc.error_class, exc.message)
            _log.error("node_unexpected_error", node=state.cursor, error=str(exc))
            return await self._fail(session, runs, run, "node_error", ErrorClass.TERMINAL, str(exc))

    # -- lifecycle helpers -------------------------------------------------

    async def _complete(self, session, runs, run, state: RunState) -> Kernel._StepResult:
        emitter = make_emitter(session)
        await self._transition(runs, run, RunStatus.COMPLETED)
        await runs.update_optimistic(
            run,
            {
                "current_state": state.to_json(),
                "output": state.output or {},
                "budget": run.budget,
            },
        )
        await emitter.emit_type(
            EventType.RUN_COMPLETED,
            run_id=run.id,
            tenant_id=run.tenant_id,
            graph=run.graph,
            payload={"has_output": state.output is not None},
        )
        from agent_os.observability.metrics import runs_total

        with contextlib.suppress(Exception):
            runs_total.labels(run.graph, "completed").inc()
        return self._StepResult(RunStatus.COMPLETED, stop=True)

    async def _pause_for_approval(
        self, session, runs, run, state: RunState, spec: ApprovalSpec, node_name: str
    ) -> Kernel._StepResult:
        from agent_os.approvals.service import ApprovalService

        emitter = make_emitter(session)
        # Checkpoint the paused state at the CURRENT cursor (gate node re-runs on resume).
        manifest = self.services.registry.get(run.graph, run.graph_version)
        new_seq = run.checkpoint_seq + 1
        await CheckpointRepository(session).save(
            run_id=run.id,
            seq=new_seq,
            node=node_name,
            status=RunStatus.WAITING_FOR_APPROVAL.value,
            state_schema_version=manifest.state_schema_version,
            checkpoint_version=manifest.checkpoint_version,
            state=state.to_json(),
        )
        await ApprovalService(session, emitter).request(
            run_id=run.id,
            tenant_id=run.tenant_id,
            checkpoint_seq=new_seq,
            action_description=spec.action_description,
            tool_name=spec.tool_name,
            arguments=spec.arguments,
            risk_level=spec.risk_level,
            policy_reason=spec.policy_reason,
        )
        await self._transition(runs, run, RunStatus.WAITING_FOR_APPROVAL)
        await runs.update_optimistic(
            run,
            {"current_state": state.to_json(), "checkpoint_seq": new_seq, "budget": run.budget},
        )
        await emitter.emit_type(
            EventType.RUN_PAUSED,
            run_id=run.id,
            tenant_id=run.tenant_id,
            node=node_name,
            checkpoint_seq=new_seq,
            payload={"reason": "approval_required"},
        )
        return self._StepResult(RunStatus.WAITING_FOR_APPROVAL, stop=True)

    async def _handle_retry(self, session, runs, run, exc: Exception) -> Kernel._StepResult:
        budget = BudgetState.model_validate(run.budget)
        from agent_os.budgets.governor import ActionKind

        budget = self.governor.account(budget, ActionKind.RETRY)
        attempt = budget.usage.retries
        emitter = make_emitter(session)
        await emitter.emit_type(
            EventType.NODE_FAILED,
            run_id=run.id,
            node=run.current_state.get("cursor"),
            payload={"error": str(exc), "attempt": attempt, "retryable": True},
        )
        if budget.hard_exhausted or attempt >= budget.limits.max_retries:
            await self._transition(runs, run, RunStatus.FAILED)
            await runs.update_optimistic(
                run,
                {
                    "budget": budget.model_dump(mode="json"),
                    "error": {
                        "code": "retries_exhausted",
                        "class": "terminal",
                        "message": str(exc),
                    },
                },
            )
            await emitter.emit_type(
                EventType.RUN_FAILED, run_id=run.id, payload={"reason": "retries_exhausted"}
            )
            return self._StepResult(RunStatus.FAILED, stop=True)
        # Bounded exponential backoff.
        backoff = min(budget.limits.max_elapsed_seconds, 0.05 * (2 ** (attempt - 1)))
        await self._transition(runs, run, RunStatus.RETRYING)
        await runs.update_optimistic(run, {"budget": budget.model_dump(mode="json")})
        return self._StepResult(RunStatus.RETRYING, stop=False, backoff_seconds=backoff)

    async def _graceful_budget_stop(
        self, session, runs, run, state: RunState, exc: BudgetExhaustedError
    ) -> Kernel._StepResult:
        emitter = make_emitter(session)
        # Partial completion if the domain produced a partial output; else failed.
        partial = state.output or state.domain.get("partial_output")
        run.budget = BudgetState.model_validate(run.budget).model_dump(mode="json")
        if partial:
            state.output = {**(partial if isinstance(partial, dict) else {}), "partial": True}
            await self._transition(runs, run, RunStatus.COMPLETED)
            await runs.update_optimistic(
                run,
                {
                    "current_state": state.to_json(),
                    "output": state.output,
                    "budget": run.budget,
                    "error": {
                        "code": exc.code,
                        "class": exc.error_class.value,
                        "message": exc.message,
                    },
                },
            )
            await emitter.emit_type(
                EventType.RUN_COMPLETED, run_id=run.id, payload={"partial": True}
            )
            return self._StepResult(RunStatus.COMPLETED, stop=True)
        await self._transition(runs, run, RunStatus.FAILED)
        await runs.update_optimistic(
            run,
            {
                "budget": run.budget,
                "error": {"code": exc.code, "class": exc.error_class.value, "message": exc.message},
            },
        )
        await emitter.emit_type(EventType.RUN_FAILED, run_id=run.id, payload={"reason": "budget"})
        return self._StepResult(RunStatus.FAILED, stop=True)

    async def _fail(
        self, session, runs, run, code: str, ec: ErrorClass, message: str
    ) -> Kernel._StepResult:
        emitter = make_emitter(session)
        await self._transition(runs, run, RunStatus.FAILED)
        await runs.update_optimistic(
            run, {"error": {"code": code, "class": ec.value, "message": message}}
        )
        await emitter.emit_type(
            EventType.RUN_FAILED, run_id=run.id, payload={"code": code, "class": ec.value}
        )
        from agent_os.observability.metrics import runs_total

        with contextlib.suppress(Exception):
            runs_total.labels(run.graph, "failed").inc()
        return self._StepResult(RunStatus.FAILED, stop=True)

    async def _cancel(self, session, runs, run, message: str) -> Kernel._StepResult:
        emitter = make_emitter(session)
        await self._transition(runs, run, RunStatus.CANCELLED)
        await runs.update_optimistic(
            run, {"error": {"code": "cancelled", "class": "cancelled", "message": message}}
        )
        await emitter.emit_type(EventType.RUN_CANCELLED, run_id=run.id)
        return self._StepResult(RunStatus.CANCELLED, stop=True)

    # -- external control --------------------------------------------------

    async def cancel_run(self, run_id: str, tenant_id: str | None = None) -> RunStatus:
        async with session_scope() as session:
            runs = RunRepository(session)
            run = await runs.get(run_id, tenant_id)
            status = RunStatus(run.status)
            if is_terminal(status):
                return status
            await self._transition(runs, run, RunStatus.CANCELLED)
            await runs.update_optimistic(
                run,
                {"error": {"code": "cancelled", "class": "cancelled", "message": "user cancel"}},
            )
            await make_emitter(session).emit_type(EventType.RUN_CANCELLED, run_id=run.id)
            return RunStatus.CANCELLED

    async def resume_run(self, run_id: str, *, permissions: set[str] | None = None) -> RunStatus:
        """Resume a run paused for approval (after the approval is resolved)."""
        async with session_scope() as session:
            runs = RunRepository(session)
            run = await runs.get(run_id)
            if RunStatus(run.status) != RunStatus.WAITING_FOR_APPROVAL:
                raise ValidationError(
                    f"Run {run_id} is not waiting for approval (status={run.status})",
                    code="not_paused",
                )
            pending = await ApprovalRepository(session).pending_for_run(run.id)
            if pending is not None:
                raise ValidationError(
                    "Approval still pending; cannot resume", code="approval_pending"
                )
        return await self.execute_run(run_id, permissions=permissions)

    # -- misc --------------------------------------------------------------

    async def _transition(self, runs: RunRepository, run: Run, dst: RunStatus) -> None:
        src = RunStatus(run.status)
        if src == dst:
            return
        assert_transition(src, dst)
        await runs.update_optimistic(run, {"status": dst.value})

    async def _latest_resolved_approval(self, session, run_id: str):
        from persistence.models.core import Approval
        from sqlalchemy import select

        stmt = (
            select(Approval)
            .where(Approval.run_id == run_id, Approval.status.in_(["approved", "rejected"]))
            .order_by(Approval.resolved_at.desc())
            .limit(1)
        )
        return (await session.execute(stmt)).scalar_one_or_none()

    def _principal_permissions(self, actor: str) -> set[str]:
        # Dev default: operator role. Real deployments pass explicit permissions.
        return set(ROLE_PERMISSIONS["operator"])

    def _artifact_service(self, session, emitter):
        from agent_os.artifacts.service import ArtifactService

        return ArtifactService(self.services.artifact_store, session, emitter)
