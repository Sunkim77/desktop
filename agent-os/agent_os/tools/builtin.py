"""Built-in demonstration tools. Safe, deterministic, and fully governed."""

from __future__ import annotations

import ast
import operator
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel, Field

from agent_os.observability.clock import utcnow
from agent_os.policy.base import RiskLevel, SideEffectClass
from agent_os.tools.base import RetryPolicy, Tool, ToolMeta

# ---------------------------------------------------------------------------
# timestamp lookup (read-only)
# ---------------------------------------------------------------------------


class _Empty(BaseModel):
    pass


class TimestampOut(BaseModel):
    iso: str
    epoch: float


class TimestampTool(Tool):
    meta = ToolMeta(
        name="timestamp",
        version="1.0.0",
        description="Return the current UTC timestamp.",
        side_effect_class=SideEffectClass.READ_ONLY,
        risk_level=RiskLevel.LOW,
        idempotent=True,
    )
    InputModel = _Empty
    OutputModel = TimestampOut

    async def execute(self, args: BaseModel, *, context: dict[str, Any]) -> TimestampOut:
        now = utcnow()
        return TimestampOut(iso=now.isoformat(), epoch=now.timestamp())


# ---------------------------------------------------------------------------
# deterministic calculator (read-only)
# ---------------------------------------------------------------------------


class CalcIn(BaseModel):
    expression: str = Field(max_length=200)


class CalcOut(BaseModel):
    result: float


_ALLOWED_OPS: dict[type[ast.AST], Callable[..., float]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
    ast.Mod: operator.mod,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}


def _safe_eval(node: ast.AST) -> float:
    if isinstance(node, ast.Expression):
        return _safe_eval(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return float(node.value)
    if isinstance(node, ast.BinOp) and type(node.op) in _ALLOWED_OPS:
        return _ALLOWED_OPS[type(node.op)](_safe_eval(node.left), _safe_eval(node.right))
    if isinstance(node, ast.UnaryOp) and type(node.op) in _ALLOWED_OPS:
        return _ALLOWED_OPS[type(node.op)](_safe_eval(node.operand))
    raise ValueError("Unsupported expression")


class CalculatorTool(Tool):
    meta = ToolMeta(
        name="calculator",
        version="1.0.0",
        description="Evaluate a safe arithmetic expression.",
        side_effect_class=SideEffectClass.READ_ONLY,
        risk_level=RiskLevel.LOW,
        idempotent=True,
    )
    InputModel = CalcIn
    OutputModel = CalcOut

    async def execute(self, args: BaseModel, *, context: dict[str, Any]) -> CalcOut:
        assert isinstance(args, CalcIn)
        tree = ast.parse(args.expression, mode="eval")
        return CalcOut(result=_safe_eval(tree))


# ---------------------------------------------------------------------------
# local knowledge lookup (read-only, fixture-backed)
# ---------------------------------------------------------------------------

_KNOWLEDGE: dict[str, list[dict[str, str]]] = {
    "checkpoint": [
        {
            "source": "kb://durability/checkpoints",
            "snippet": "Durable checkpoints let a run resume after process restart by "
            "restoring the last persisted state.",
        },
        {
            "source": "kb://durability/optimistic",
            "snippet": "Optimistic concurrency control uses a version token to reject "
            "conflicting concurrent updates.",
        },
    ],
    "approval": [
        {
            "source": "kb://governance/approvals",
            "snippet": "Human approval gates pause a run durably until an operator "
            "approves or rejects a high-risk action.",
        }
    ],
    "budget": [
        {
            "source": "kb://governance/budgets",
            "snippet": "Budgets bound model calls, tokens, cost, and steps, reserving "
            "part of the budget for verification.",
        }
    ],
    "default": [
        {
            "source": "kb://general/agentos",
            "snippet": "AgentOS is a domain-agnostic runtime kernel with pluggable domain graphs.",
        }
    ],
}


class KnowledgeIn(BaseModel):
    query: str = Field(max_length=500)
    limit: int = Field(default=3, ge=1, le=10)


class KnowledgeHit(BaseModel):
    source: str
    snippet: str
    score: float


class KnowledgeOut(BaseModel):
    hits: list[KnowledgeHit]


class KnowledgeLookupTool(Tool):
    meta = ToolMeta(
        name="knowledge_lookup",
        version="1.0.0",
        description="Look up evidence snippets from the local fixture knowledge base.",
        side_effect_class=SideEffectClass.READ_ONLY,
        risk_level=RiskLevel.LOW,
        idempotent=True,
    )
    InputModel = KnowledgeIn
    OutputModel = KnowledgeOut

    async def execute(self, args: BaseModel, *, context: dict[str, Any]) -> KnowledgeOut:
        assert isinstance(args, KnowledgeIn)
        q = args.query.lower()
        hits: list[KnowledgeHit] = []
        for keyword, docs in _KNOWLEDGE.items():
            if keyword == "default":
                continue
            if keyword in q:
                for d in docs:
                    hits.append(KnowledgeHit(source=d["source"], snippet=d["snippet"], score=1.0))
        if not hits:
            for d in _KNOWLEDGE["default"]:
                hits.append(KnowledgeHit(source=d["source"], snippet=d["snippet"], score=0.5))
        return KnowledgeOut(hits=hits[: args.limit])


# ---------------------------------------------------------------------------
# artifact writer (reversible write)
# ---------------------------------------------------------------------------


class ArtifactWriteIn(BaseModel):
    name: str = Field(max_length=256)
    content: str
    mime_type: str = "text/plain"


class ArtifactWriteOut(BaseModel):
    artifact_id: str
    content_hash: str
    uri: str


class ArtifactWriterTool(Tool):
    meta = ToolMeta(
        name="artifact_writer",
        version="1.0.0",
        description="Persist a text artifact outside graph state and return its reference.",
        side_effect_class=SideEffectClass.REVERSIBLE_WRITE,
        risk_level=RiskLevel.LOW,
        idempotent=True,
    )
    InputModel = ArtifactWriteIn
    OutputModel = ArtifactWriteOut

    async def execute(self, args: BaseModel, *, context: dict[str, Any]) -> ArtifactWriteOut:
        assert isinstance(args, ArtifactWriteIn)
        store = context["artifact_store"]
        meta = await store.put(
            tenant_id=context["tenant_id"],
            run_id=context.get("run_id"),
            name=args.name,
            data=args.content.encode("utf-8"),
            mime_type=args.mime_type,
            provenance={"tool": "artifact_writer", "node": context.get("node")},
        )
        return ArtifactWriteOut(artifact_id=meta.id, content_hash=meta.content_hash, uri=meta.uri)


# ---------------------------------------------------------------------------
# simulated external operation (external execution, idempotent, persists receipt)
# ---------------------------------------------------------------------------


class SimOpIn(BaseModel):
    operation: str = Field(max_length=128)
    target: str = Field(max_length=256)
    payload: dict[str, Any] = Field(default_factory=dict)


class SimOpOut(BaseModel):
    receipt_id: str
    operation: str
    target: str
    status: str
    idempotent_replay: bool = False


class SimulatedExternalOperationTool(Tool):
    """A stand-in for a real external side effect. It is deterministic and
    idempotent: the receipt id is derived from the arguments, and the runner's
    idempotency layer guarantees the receipt is written at most once."""

    meta = ToolMeta(
        name="simulated_operation",
        version="1.0.0",
        description="Perform a simulated, idempotent external operation and persist a receipt.",
        side_effect_class=SideEffectClass.EXTERNAL_EXECUTION,
        risk_level=RiskLevel.HIGH,
        required_permissions=("ops:execute",),
        timeout_seconds=10.0,
        retry_policy=RetryPolicy(max_attempts=1),
        idempotent=True,
        requires_approval=True,
    )
    InputModel = SimOpIn
    OutputModel = SimOpOut

    async def execute(self, args: BaseModel, *, context: dict[str, Any]) -> SimOpOut:
        assert isinstance(args, SimOpIn)
        import hashlib

        key = f"{args.operation}:{args.target}:{sorted(args.payload.items())}"
        receipt_id = hashlib.sha256(key.encode()).hexdigest()[:24]
        # Persist a receipt as an artifact so the side effect is externally visible.
        store = context.get("artifact_store")
        if store is not None:
            await store.put(
                tenant_id=context["tenant_id"],
                run_id=context.get("run_id"),
                name=f"receipt-{receipt_id}.json",
                data=(
                    f'{{"receipt_id":"{receipt_id}","operation":"{args.operation}",'
                    f'"target":"{args.target}"}}'
                ).encode(),
                mime_type="application/json",
                provenance={"tool": "simulated_operation"},
            )
        return SimOpOut(
            receipt_id=receipt_id,
            operation=args.operation,
            target=args.target,
            status="succeeded",
        )
