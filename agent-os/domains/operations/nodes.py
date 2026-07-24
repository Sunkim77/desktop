"""Operations graph nodes. Proves side-effect governance: policy → prepare →
approval gate → idempotent execute → verify.
"""

from __future__ import annotations

import hashlib

from agent_os.graphs.contract import END
from agent_os.graphs.executor import ApprovalSpec, NodeContext, NodeResult
from agent_os.observability.events import EventType
from agent_os.policy.base import PolicyRequest, RiskLevel
from agent_os.state.schema import Decision, RunState

TOOL = "simulated_operation"


def _idempotency_key(state: RunState) -> str:
    proposed = state.domain.get("proposed", {})
    raw = f"{state.run_id}:{proposed.get('operation')}:{proposed.get('target')}"
    return "op-" + hashlib.sha256(raw.encode()).hexdigest()[:24]


async def intake(ctx: NodeContext, state: RunState) -> NodeResult:
    state.domain["operation"] = state.domain["input"]["operation"]
    state.domain["target"] = state.domain["input"]["target"]
    state.record.decisions.append(
        Decision(node="intake", summary="captured operation request", reason="normalize input")
    )
    return NodeResult(next="plan")


async def plan(ctx: NodeContext, state: RunState) -> NodeResult:
    state.record.plan = [
        "Evaluate policy for the requested operation",
        "Prepare the proposed operation",
        "Obtain human approval if required",
        "Execute idempotently and verify the receipt",
    ]
    return NodeResult(next="policy_evaluation")


async def policy_evaluation(ctx: NodeContext, state: RunState) -> NodeResult:
    tool = ctx.tool_runner.registry.get(TOOL)
    req = PolicyRequest(
        tenant=ctx.tenant_id,
        actor=ctx.actor,
        graph=ctx.graph,
        node="policy_evaluation",
        requested_tool=TOOL,
        side_effect_class=tool.meta.side_effect_class,
        risk_level=tool.meta.risk_level,
    )
    result = await ctx.tool_runner.policy.evaluate(req)
    state.domain["policy"] = {
        "decision": result.decision.value,
        "reason_code": result.reason_code,
        "explanation": result.explanation,
    }
    state.record.policy_decisions.append(
        {
            "node": "policy_evaluation",
            "decision": result.decision.value,
            "reason": result.reason_code,
        }
    )
    await ctx.emitter.emit_type(
        EventType.POLICY_EVALUATED,
        run_id=ctx.run_id,
        tenant_id=ctx.tenant_id,
        node="policy_evaluation",
        payload={"decision": result.decision.value, "reason_code": result.reason_code},
    )
    if result.decision.value == "deny":
        state.output = {
            "operation": state.domain["operation"],
            "target": state.domain["target"],
            "status": "failed",
            "approved": False,
            "verification_passed": False,
            "policy_reason": result.reason_code,
        }
        return NodeResult(next="complete")
    return NodeResult(next="prepare")


async def prepare(ctx: NodeContext, state: RunState) -> NodeResult:
    state.domain["proposed"] = {
        "operation": state.domain["operation"],
        "target": state.domain["target"],
        "payload": state.domain["input"].get("payload", {}),
    }
    return NodeResult(next="approval_gate")


async def approval_gate(ctx: NodeContext, state: RunState) -> NodeResult:
    """Pause durably for approval when required; resume here after resolution."""
    approval = state.domain.get("approval")
    if approval is not None:
        # We are resuming after a human decision.
        if approval.get("status") == "approved":
            state.domain["approved"] = True
            state.domain["approver"] = approval.get("approver")
            state.record.decisions.append(
                Decision(
                    node="approval_gate",
                    summary="approved by operator",
                    reason=str(approval.get("approver")),
                )
            )
            return NodeResult(next="execute")
        # rejected
        state.output = {
            "operation": state.domain["operation"],
            "target": state.domain["target"],
            "status": "rejected",
            "approved": False,
            "approver": approval.get("approver"),
            "verification_passed": False,
            "policy_reason": state.domain.get("policy", {}).get("reason_code", ""),
        }
        return NodeResult(next="complete")

    # First pass: decide whether approval is required.
    tool = ctx.tool_runner.registry.get(TOOL)
    policy_requires = state.domain.get("policy", {}).get("decision") == "require_approval"
    forced = state.domain["input"].get("require_approval")
    requires = tool.meta.requires_approval or policy_requires or bool(forced)
    if forced is False:
        requires = False

    if requires:
        proposed = state.domain["proposed"]
        return NodeResult(
            pause=ApprovalSpec(
                action_description=(f"Execute '{proposed['operation']}' on '{proposed['target']}'"),
                tool_name=TOOL,
                arguments=proposed,
                risk_level=tool.meta.risk_level.value,
                policy_reason=state.domain.get("policy", {}).get("reason_code", "high_risk"),
            )
        )
    state.domain["approved"] = True
    return NodeResult(next="execute")


async def execute(ctx: NodeContext, state: RunState) -> NodeResult:
    """Execute the operation idempotently. Approval (if any) was granted at the gate."""
    proposed = state.domain["proposed"]
    out = await ctx.call_tool(
        TOOL,
        proposed,
        risk_level=RiskLevel.HIGH,
        idempotency_key=_idempotency_key(state),
        approval_granted=bool(state.domain.get("approved")),
    )
    state.domain["receipt_id"] = out.receipt_id
    state.domain["idempotent_replay"] = bool(getattr(out, "idempotent_replay", False))
    state.domain["exec_status"] = out.status
    return NodeResult(next="verify")


async def verify(ctx: NodeContext, state: RunState) -> NodeResult:
    receipt = state.domain.get("receipt_id")
    passed = bool(receipt) and state.domain.get("exec_status") == "succeeded"
    from persistence.repositories.misc import VerificationRepository

    await VerificationRepository(ctx.tool_runner.session).record(
        run_id=ctx.run_id,
        node="verify",
        passed=passed,
        score=1.0 if passed else 0.0,
        findings={"receipt_id": receipt},
    )
    await ctx.emitter.emit_type(
        EventType.VERIFICATION_COMPLETED,
        run_id=ctx.run_id,
        node="verify",
        payload={"passed": passed},
    )
    state.output = {
        "operation": state.domain["operation"],
        "target": state.domain["target"],
        "status": "succeeded" if passed else "failed",
        "receipt_id": receipt,
        "approved": bool(state.domain.get("approved")),
        "approver": state.domain.get("approver"),
        "idempotent_replay": state.domain.get("idempotent_replay", False),
        "verification_passed": passed,
        "policy_reason": state.domain.get("policy", {}).get("reason_code", ""),
    }
    return NodeResult(next="complete")


async def complete(ctx: NodeContext, state: RunState) -> NodeResult:
    return NodeResult(next=END)


NODES = {
    "intake": intake,
    "plan": plan,
    "policy_evaluation": policy_evaluation,
    "prepare": prepare,
    "approval_gate": approval_gate,
    "execute": execute,
    "verify": verify,
    "complete": complete,
}
