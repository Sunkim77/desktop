"""Typed tool protocol. Every tool declares full governance metadata."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel

from agent_os.policy.base import RiskLevel, SideEffectClass


@dataclass(frozen=True)
class RetryPolicy:
    max_attempts: int = 1
    base_delay_seconds: float = 0.2
    max_delay_seconds: float = 5.0


@dataclass(frozen=True)
class ToolMeta:
    name: str
    version: str
    description: str
    side_effect_class: SideEffectClass
    risk_level: RiskLevel
    required_permissions: tuple[str, ...] = ()
    timeout_seconds: float = 15.0
    retry_policy: RetryPolicy = field(default_factory=RetryPolicy)
    idempotent: bool = False
    requires_approval: bool = False


class Tool(ABC):
    """A governed capability. Input/output are validated against Pydantic models."""

    meta: ToolMeta
    InputModel: type[BaseModel]
    OutputModel: type[BaseModel]

    @abstractmethod
    async def execute(self, args: BaseModel, *, context: dict[str, Any]) -> BaseModel:
        """Perform the tool action. ``context`` carries run/tenant identifiers and
        injected services (e.g. artifact store). Must be pure w.r.t. retries when
        ``meta.idempotent`` is True."""

    def input_schema(self) -> dict[str, Any]:
        return self.InputModel.model_json_schema()

    def output_schema(self) -> dict[str, Any]:
        return self.OutputModel.model_json_schema()

    def validate_input(self, arguments: dict[str, Any]) -> BaseModel:
        return self.InputModel.model_validate(arguments)

    def validate_output(self, output: Any) -> BaseModel:
        if isinstance(output, self.OutputModel):
            return output
        return self.OutputModel.model_validate(output)
