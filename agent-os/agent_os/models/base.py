"""Provider-neutral model request/response contract (ADR-0004).

No domain graph may import a provider SDK. All model calls go through the router,
which selects a provider implementing ``ModelProvider``.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field

from agent_os.observability.clock import new_id


class Capability(str, Enum):
    TEXT = "text"
    CHAT = "chat"
    JSON = "json"
    EMBEDDING = "embedding"
    REASONING = "reasoning"
    LONG_CONTEXT = "long_context"


class LatencyClass(str, Enum):
    FAST = "fast"
    STANDARD = "standard"
    BATCH = "batch"


class DataSensitivity(str, Enum):
    PUBLIC = "public"
    INTERNAL = "internal"
    CONFIDENTIAL = "confidential"
    RESTRICTED = "restricted"


class Message(BaseModel):
    role: str
    content: str


class ModelRequest(BaseModel):
    request_id: str = Field(default_factory=new_id)
    messages: list[Message] = Field(default_factory=list)
    prompt: str | None = None
    required_capabilities: list[Capability] = Field(default_factory=lambda: [Capability.CHAT])
    latency_class: LatencyClass = LatencyClass.STANDARD
    data_sensitivity: DataSensitivity = DataSensitivity.INTERNAL
    max_tokens: int = 512
    temperature: float = 0.0
    model_allowlist: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)

    def as_prompt(self) -> str:
        if self.prompt is not None:
            return self.prompt
        return "\n".join(f"{m.role}: {m.content}" for m in self.messages)


class Usage(BaseModel):
    prompt_tokens: int = 0
    completion_tokens: int = 0

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens


class ModelResponse(BaseModel):
    request_id: str
    provider: str
    model: str
    text: str = ""
    embedding: list[float] | None = None
    usage: Usage = Field(default_factory=Usage)
    latency_ms: float = 0.0
    estimated_cost_usd: float = 0.0
    retry_count: int = 0
    finish_reason: str = "stop"
    raw_metadata: dict[str, Any] = Field(default_factory=dict)


class ModelProvider(ABC):
    """Interface every provider adapter implements."""

    name: str = "provider"

    @abstractmethod
    def capabilities(self) -> set[Capability]: ...

    @abstractmethod
    async def available(self) -> bool: ...

    @abstractmethod
    def models(self) -> list[str]: ...

    @abstractmethod
    def estimate_cost(self, request: ModelRequest) -> float:
        """Estimated USD cost for the request (pre-execution)."""

    @abstractmethod
    async def generate(self, request: ModelRequest, model: str) -> ModelResponse: ...
