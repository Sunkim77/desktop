"""Run state and operational-record schemas.

State stores INSPECTABLE OPERATIONAL RECORDS only — never hidden chain-of-thought.
Domains extend ``RunState`` with a typed ``domain`` payload. The kernel owns the
common envelope (plan, decisions, evidence, verification, etc.).
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from agent_os.observability.clock import new_id

STATE_SCHEMA_VERSION = 2
CHECKPOINT_VERSION = 1


class Decision(BaseModel):
    node: str
    summary: str
    reason: str
    ts: str | None = None


class EvidenceRef(BaseModel):
    id: str = Field(default_factory=new_id)
    source: str
    snippet: str
    uri: str | None = None
    score: float = 0.0


class ModelCallRecord(BaseModel):
    request_id: str
    provider: str
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_ms: float = 0.0
    estimated_cost_usd: float = 0.0
    retry_count: int = 0


class ToolCallRecord(BaseModel):
    call_id: str
    tool: str
    side_effect_class: str
    status: str
    idempotency_key: str | None = None


class VerificationFinding(BaseModel):
    check: str
    severity: str = "info"
    passed: bool = True
    message: str = ""


class VerificationSummary(BaseModel):
    passed: bool = False
    score: float = 0.0
    findings: list[VerificationFinding] = Field(default_factory=list)
    retry_recommended: bool = False
    required_corrections: list[str] = Field(default_factory=list)


class OperationalRecord(BaseModel):
    """The inspectable audit trail carried in state."""

    plan: list[str] = Field(default_factory=list)
    decisions: list[Decision] = Field(default_factory=list)
    evidence: list[EvidenceRef] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    uncertainties: list[str] = Field(default_factory=list)
    model_calls: list[ModelCallRecord] = Field(default_factory=list)
    tool_calls: list[ToolCallRecord] = Field(default_factory=list)
    verifications: list[VerificationSummary] = Field(default_factory=list)
    policy_decisions: list[dict[str, Any]] = Field(default_factory=list)
    errors: list[dict[str, Any]] = Field(default_factory=list)
    artifacts: list[str] = Field(default_factory=list)


class RunState(BaseModel):
    """Kernel-owned run state envelope. Domains put typed data under ``domain``."""

    schema_version: int = STATE_SCHEMA_VERSION
    run_id: str
    tenant_id: str
    graph: str
    graph_version: str
    thread_id: str | None = None
    cursor: str = "__start__"  # next node to execute
    correction_count: int = 0
    record: OperationalRecord = Field(default_factory=OperationalRecord)
    domain: dict[str, Any] = Field(default_factory=dict)
    output: dict[str, Any] | None = None

    def to_json(self) -> dict[str, Any]:
        return self.model_dump(mode="json")

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> RunState:
        return cls.model_validate(data)
