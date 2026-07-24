"""Policy engine contracts (ADR-0005). Default-deny for irreversible/external
side effects. Outputs are structured, versioned, and persisted.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class Decision(str, Enum):
    ALLOW = "allow"
    DENY = "deny"
    REQUIRE_APPROVAL = "require_approval"


class SideEffectClass(str, Enum):
    READ_ONLY = "read_only"
    REVERSIBLE_WRITE = "reversible_write"
    IRREVERSIBLE_WRITE = "irreversible_write"
    EXTERNAL_EXECUTION = "external_execution"


class RiskLevel(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class PolicyRequest(BaseModel):
    tenant: str
    actor: str
    graph: str
    node: str | None = None
    environment: str = "local"
    requested_model: str | None = None
    requested_tool: str | None = None
    side_effect_class: SideEffectClass = SideEffectClass.READ_ONLY
    risk_level: RiskLevel = RiskLevel.LOW
    data_classification: str = "internal"
    remaining_budget: dict[str, Any] = Field(default_factory=dict)
    previous_decisions: list[str] = Field(default_factory=list)
    context: dict[str, Any] = Field(default_factory=dict)


class PolicyResult(BaseModel):
    decision: Decision
    reason_code: str
    explanation: str
    constraints: dict[str, Any] = Field(default_factory=dict)
    policy_version: str = "1"

    @property
    def allowed(self) -> bool:
        return self.decision == Decision.ALLOW

    @property
    def requires_approval(self) -> bool:
        return self.decision == Decision.REQUIRE_APPROVAL


class PolicyEngine(ABC):
    version: str = "1"

    @abstractmethod
    async def evaluate(self, request: PolicyRequest) -> PolicyResult: ...
