"""Deterministic graph executor and the node execution context.

A node is ``async (ctx, state) -> NodeResult``. Nodes mutate ``state`` in place
(appending to the operational record) and return the next node name, or a pause
request (for approval gates), or completion. The kernel checkpoints after every
node, so pause/resume and restart-recovery fall out naturally.

Nodes NEVER call a provider SDK or a tool directly — they go through the governed
``ctx.call_model`` / ``ctx.call_tool`` helpers, which enforce budget, policy,
permissions, approval, idempotency, and emit events.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from agent_os.budgets.governor import ActionKind, BudgetGovernor, BudgetOutcome, BudgetState
from agent_os.errors import BudgetExhaustedError
from agent_os.models.base import ModelRequest, ModelResponse
from agent_os.observability.events import EventEmitter, EventType
from agent_os.observability.logging import get_logger
from agent_os.state.schema import ModelCallRecord, RunState

if TYPE_CHECKING:
    from agent_os.policy.base import RiskLevel
    from agent_os.tools.runner import ToolRunner

_log = get_logger("executor")


@dataclass
class ApprovalSpec:
    """A node's request to pause for human approval."""

    action_description: str
    tool_name: str | None = None
    arguments: dict[str, Any] = field(default_factory=dict)
    risk_level: str = "high"
    policy_reason: str = ""


@dataclass
class NodeResult:
    next: str | None = None  # next node name, or END
    pause: ApprovalSpec | None = None


@dataclass
class NodeContext:
    """Runtime services handed to each node. Assembled by the kernel per run."""

    run_id: str
    tenant_id: str
    actor: str
    graph: str
    graph_version: str
    thread_id: str | None
    trace_id: str
    node: str
    emitter: EventEmitter
    router: Any  # ModelRouter
    tool_runner: ToolRunner
    budget: BudgetState
    governor: BudgetGovernor = field(default_factory=BudgetGovernor)
    checkpoint_seq: int = 0

    async def call_model(
        self, request: ModelRequest, *, task: str | None = None, context: dict | None = None
    ) -> ModelResponse:
        """Governed model call: budget pre-check, event, execute, account, record."""
        if task is not None:
            request.metadata.setdefault("task", task)
        if context is not None:
            request.metadata.setdefault("context", context)

        est_cost = 0.0
        # Estimate via router's primary provider for the pre-check.
        try:
            decision = await self.router.route(request)
            provider = self.router.providers[decision.provider]
            est_cost = provider.estimate_cost(request)
        except Exception:
            est_cost = 0.0

        check = self.governor.check(
            self.budget,
            ActionKind.MODEL_CALL,
            est_tokens=request.max_tokens,
            est_cost_usd=est_cost,
        )
        if check.outcome == BudgetOutcome.HARD_EXHAUSTED:
            await self.emitter.emit_type(
                EventType.BUDGET_EXHAUSTED,
                run_id=self.run_id,
                tenant_id=self.tenant_id,
                node=self.node,
                payload={"reason": check.reason, "kind": "model_call"},
            )
            raise BudgetExhaustedError(
                f"Model call blocked: {check.reason}", details={"node": self.node}
            )
        if check.outcome == BudgetOutcome.SOFT_WARNING:
            await self.emitter.emit_type(
                EventType.BUDGET_WARNING,
                run_id=self.run_id,
                node=self.node,
                payload={"reason": check.reason},
            )
            if check.suggest_cheaper_model and "mock-small" in [
                m for p in self.router.providers.values() for m in p.models()
            ]:
                request.model_allowlist = request.model_allowlist or ["mock-small"]

        await self.emitter.emit_type(
            EventType.MODEL_REQUESTED,
            run_id=self.run_id,
            tenant_id=self.tenant_id,
            node=self.node,
            model_request_id=request.request_id,
            payload={"capabilities": [c.value for c in request.required_capabilities]},
        )
        try:
            resp = await self.router.generate(request, cost_ceiling_usd=check.remaining_cost_usd)
        except Exception as exc:
            await self.emitter.emit_type(
                EventType.MODEL_FAILED,
                run_id=self.run_id,
                node=self.node,
                model_request_id=request.request_id,
                payload={"error": str(exc)},
            )
            raise

        self.budget = self.governor.account(
            self.budget,
            ActionKind.MODEL_CALL,
            tokens=resp.usage.total_tokens,
            cost_usd=resp.estimated_cost_usd,
            elapsed_seconds=resp.latency_ms / 1000.0,
        )
        await self.emitter.emit_type(
            EventType.MODEL_COMPLETED,
            run_id=self.run_id,
            node=self.node,
            model_request_id=request.request_id,
            payload={
                "provider": resp.provider,
                "model": resp.model,
                "tokens": resp.usage.total_tokens,
                "cost_usd": resp.estimated_cost_usd,
                "latency_ms": resp.latency_ms,
                "retry_count": resp.retry_count,
            },
        )
        return resp

    def record_model_call(self, state: RunState, resp: ModelResponse) -> None:
        state.record.model_calls.append(
            ModelCallRecord(
                request_id=resp.request_id,
                provider=resp.provider,
                model=resp.model,
                prompt_tokens=resp.usage.prompt_tokens,
                completion_tokens=resp.usage.completion_tokens,
                latency_ms=resp.latency_ms,
                estimated_cost_usd=resp.estimated_cost_usd,
                retry_count=resp.retry_count,
            )
        )

    async def call_tool(
        self,
        name: str,
        arguments: dict[str, Any],
        *,
        risk_level: RiskLevel | None = None,
        idempotency_key: str | None = None,
        approval_granted: bool = False,
    ) -> Any:
        """Governed tool call via the ToolRunner (policy/permission/budget/approval/
        idempotency/execute/validate/persist)."""
        return await self.tool_runner.run(
            ctx=self,
            name=name,
            arguments=arguments,
            risk_level=risk_level,
            idempotency_key=idempotency_key,
            approval_granted=approval_granted,
        )
