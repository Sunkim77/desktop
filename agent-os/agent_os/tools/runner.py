"""Governed tool execution. Implements the full pre/post pipeline:

  validate → policy → permissions → budget → (approval) → idempotency →
  execute w/ timeout → validate output → events → persist record.

Non-idempotent writes are never auto-retried.
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any

from persistence.repositories.misc import PolicyDecisionRepository, ToolExecutionRepository
from sqlalchemy.ext.asyncio import AsyncSession

from agent_os.budgets.governor import ActionKind, BudgetOutcome
from agent_os.errors import (
    ApprovalRequiredError,
    BudgetExhaustedError,
    PolicyDeniedError,
    ToolExecutionError,
    ValidationError,
)
from agent_os.observability.clock import new_id
from agent_os.observability.events import EventType
from agent_os.observability.logging import get_logger
from agent_os.policy.base import (
    Decision,
    PolicyEngine,
    PolicyRequest,
    RiskLevel,
    SideEffectClass,
)
from agent_os.state.schema import ToolCallRecord
from agent_os.tools.registry import ToolRegistry

if TYPE_CHECKING:
    from agent_os.artifacts.store import ArtifactStore
    from agent_os.graphs.executor import NodeContext

_log = get_logger("tool_runner")


class ToolRunner:
    def __init__(
        self,
        registry: ToolRegistry,
        policy: PolicyEngine,
        session: AsyncSession,
        artifact_store: ArtifactStore,
        permissions: set[str],
        state: Any = None,  # RunState, for appending ToolCallRecord
    ) -> None:
        self.registry = registry
        self.policy = policy
        self.session = session
        self.artifact_store = artifact_store
        self.permissions = permissions
        self.state = state

    async def run(
        self,
        *,
        ctx: NodeContext,
        name: str,
        arguments: dict[str, Any],
        risk_level: RiskLevel | None = None,
        idempotency_key: str | None = None,
        approval_granted: bool = False,
    ) -> Any:
        tool = self.registry.get(name)
        meta = tool.meta
        risk = risk_level or meta.risk_level
        call_id = new_id()

        # 1) validate input
        try:
            args = tool.validate_input(arguments)
        except Exception as exc:
            raise ValidationError(
                f"Invalid input for tool '{name}': {exc}", code="tool_input_invalid"
            ) from exc

        # 2) policy
        policy_req = PolicyRequest(
            tenant=ctx.tenant_id,
            actor=ctx.actor,
            graph=ctx.graph,
            node=ctx.node,
            requested_tool=name,
            side_effect_class=meta.side_effect_class,
            risk_level=risk,
            remaining_budget={"hard_exhausted": ctx.budget.hard_exhausted},
        )
        result = await self.policy.evaluate(policy_req)
        await PolicyDecisionRepository(self.session).record(
            run_id=ctx.run_id,
            tenant_id=ctx.tenant_id,
            decision=result.decision.value,
            reason_code=result.reason_code,
            explanation=result.explanation,
            policy_version=result.policy_version,
            subject={"tool": name, "risk": risk.value, "sec": meta.side_effect_class.value},
            constraints=result.constraints,
        )
        await ctx.emitter.emit_type(
            EventType.POLICY_EVALUATED,
            run_id=ctx.run_id,
            tenant_id=ctx.tenant_id,
            node=ctx.node,
            tool_call_id=call_id,
            payload={"decision": result.decision.value, "reason_code": result.reason_code},
        )
        if self.state is not None:
            self.state.record.policy_decisions.append(
                {"tool": name, "decision": result.decision.value, "reason": result.reason_code}
            )
        if result.decision == Decision.DENY:
            raise PolicyDeniedError(result.explanation, details={"reason": result.reason_code})
        if result.decision == Decision.REQUIRE_APPROVAL and not approval_granted:
            # Safety net: approval must be handled by a graph gate node before here.
            raise ApprovalRequiredError(
                result.explanation, details={"reason": result.reason_code, "tool": name}
            )

        # 3) permissions
        missing = set(meta.required_permissions) - self.permissions
        if missing:
            raise PolicyDeniedError(
                f"Actor lacks permissions: {sorted(missing)}",
                code="missing_permissions",
                details={"missing": sorted(missing)},
            )

        # 4) budget pre-check
        is_external = meta.side_effect_class in (
            SideEffectClass.EXTERNAL_EXECUTION,
            SideEffectClass.IRREVERSIBLE_WRITE,
        )
        check = ctx.governor.check(ctx.budget, ActionKind.TOOL_CALL)
        if check.outcome == BudgetOutcome.HARD_EXHAUSTED:
            raise BudgetExhaustedError(
                f"Tool '{name}' blocked by budget: {check.reason}",
                details={"tool": name},
            )

        # 5) idempotency — replay a prior successful execution if key matches
        exec_repo = ToolExecutionRepository(self.session)
        if meta.idempotent and idempotency_key:
            prior = await exec_repo.find_by_idempotency(ctx.tenant_id, idempotency_key)
            if prior is not None and prior.status == "completed":
                await ctx.emitter.emit_type(
                    EventType.TOOL_COMPLETED,
                    run_id=ctx.run_id,
                    node=ctx.node,
                    tool_call_id=call_id,
                    payload={"tool": name, "idempotent_replay": True},
                )
                out = dict(prior.output or {})
                out["idempotent_replay"] = True
                return tool.OutputModel.model_validate(out) if prior.output else None

        # 6) events + execute with timeout
        await ctx.emitter.emit_type(
            EventType.TOOL_REQUESTED,
            run_id=ctx.run_id,
            node=ctx.node,
            tool_call_id=call_id,
            payload={"tool": name, "sec": meta.side_effect_class.value, "risk": risk.value},
        )
        await ctx.emitter.emit_type(
            EventType.TOOL_STARTED, run_id=ctx.run_id, node=ctx.node, tool_call_id=call_id
        )
        exec_context = {
            "tenant_id": ctx.tenant_id,
            "run_id": ctx.run_id,
            "node": ctx.node,
            "artifact_store": self.artifact_store,
        }
        try:
            output = await asyncio.wait_for(
                tool.execute(args, context=exec_context), timeout=meta.timeout_seconds
            )
            validated = tool.validate_output(output)
        except TimeoutError as exc:
            await self._persist_failure(exec_repo, ctx, name, meta, idempotency_key, str(exc))
            await ctx.emitter.emit_type(
                EventType.TOOL_FAILED,
                run_id=ctx.run_id,
                node=ctx.node,
                tool_call_id=call_id,
                payload={"tool": name, "error": "timeout"},
            )
            raise ToolExecutionError(
                f"Tool '{name}' timed out after {meta.timeout_seconds}s", code="tool_timeout"
            ) from exc
        except Exception as exc:
            await self._persist_failure(exec_repo, ctx, name, meta, idempotency_key, str(exc))
            await ctx.emitter.emit_type(
                EventType.TOOL_FAILED,
                run_id=ctx.run_id,
                node=ctx.node,
                tool_call_id=call_id,
                payload={"tool": name, "error": str(exc)},
            )
            raise ToolExecutionError(
                f"Tool '{name}' failed: {exc}", details={"tool": name}
            ) from exc

        # 7) account budget (+ external write counter)
        ctx.budget = ctx.governor.account(ctx.budget, ActionKind.TOOL_CALL)
        if is_external:
            ctx.budget = ctx.governor.account(ctx.budget, ActionKind.EXTERNAL_WRITE)

        # 8) persist execution record (idempotency anchor)
        await exec_repo.create(
            run_id=ctx.run_id,
            tenant_id=ctx.tenant_id,
            tool_name=name,
            tool_version=meta.version,
            call_id=call_id,
            idempotency_key=idempotency_key,
            side_effect_class=meta.side_effect_class.value,
            status="completed",
            input=args.model_dump(mode="json"),
            output=validated.model_dump(mode="json"),
        )
        if self.state is not None:
            self.state.record.tool_calls.append(
                ToolCallRecord(
                    call_id=call_id,
                    tool=name,
                    side_effect_class=meta.side_effect_class.value,
                    status="completed",
                    idempotency_key=idempotency_key,
                )
            )
        await ctx.emitter.emit_type(
            EventType.TOOL_COMPLETED,
            run_id=ctx.run_id,
            node=ctx.node,
            tool_call_id=call_id,
            payload={"tool": name, "idempotent_replay": False},
        )
        return validated

    async def _persist_failure(
        self,
        exec_repo: ToolExecutionRepository,
        ctx: NodeContext,
        name: str,
        meta: Any,
        idempotency_key: str | None,
        error: str,
    ) -> None:
        # Failures are recorded but do NOT claim the idempotency key for writes,
        # so a legitimate retry of an idempotent op can still proceed.
        await exec_repo.create(
            run_id=ctx.run_id,
            tenant_id=ctx.tenant_id,
            tool_name=name,
            tool_version=meta.version,
            call_id=new_id(),
            idempotency_key=None,
            side_effect_class=meta.side_effect_class.value,
            status="failed",
            input={},
            error={"message": error},
        )
