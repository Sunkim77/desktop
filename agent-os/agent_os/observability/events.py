"""Typed events. Emitted for the full run lifecycle and persisted for replay.

Observability failures must never corrupt the primary workflow: the emitter
swallows sink errors and logs them instead of propagating.
"""

from __future__ import annotations

from enum import Enum
from typing import Any, Protocol

from pydantic import BaseModel, Field

from agent_os.observability.clock import new_id, utcnow
from agent_os.observability.logging import get_logger
from agent_os.observability.redaction import redact

_log = get_logger("events")


class EventType(str, Enum):
    RUN_CREATED = "run.created"
    RUN_STARTED = "run.started"
    RUN_PAUSED = "run.paused"
    RUN_RESUMED = "run.resumed"
    RUN_COMPLETED = "run.completed"
    RUN_FAILED = "run.failed"
    RUN_CANCELLED = "run.cancelled"
    NODE_STARTED = "node.started"
    NODE_COMPLETED = "node.completed"
    NODE_FAILED = "node.failed"
    MODEL_REQUESTED = "model.requested"
    MODEL_COMPLETED = "model.completed"
    MODEL_FAILED = "model.failed"
    TOOL_REQUESTED = "tool.requested"
    TOOL_APPROVED = "tool.approved"
    TOOL_STARTED = "tool.started"
    TOOL_COMPLETED = "tool.completed"
    TOOL_FAILED = "tool.failed"
    POLICY_EVALUATED = "policy.evaluated"
    BUDGET_WARNING = "budget.warning"
    BUDGET_EXHAUSTED = "budget.exhausted"
    VERIFICATION_COMPLETED = "verification.completed"
    APPROVAL_REQUESTED = "approval.requested"
    APPROVAL_RESOLVED = "approval.resolved"
    ARTIFACT_CREATED = "artifact.created"
    CHECKPOINT_SAVED = "checkpoint.saved"


class Event(BaseModel):
    """A single operational event. Correlation ids make runs fully traceable."""

    event_id: str = Field(default_factory=new_id)
    type: EventType
    ts: Any = Field(default_factory=utcnow)
    # Correlation identifiers (any may be null depending on event).
    trace_id: str | None = None
    run_id: str | None = None
    thread_id: str | None = None
    tenant_id: str | None = None
    graph: str | None = None
    graph_version: str | None = None
    node: str | None = None
    checkpoint_seq: int | None = None
    model_request_id: str | None = None
    tool_call_id: str | None = None
    approval_id: str | None = None
    artifact_id: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)

    def redacted(self) -> Event:
        return self.model_copy(update={"payload": redact(self.payload)})


class EventSink(Protocol):
    async def emit(self, event: Event) -> None: ...


class EventEmitter:
    """Fans out events to sinks. Never raises into the caller."""

    def __init__(self, sinks: list[EventSink] | None = None) -> None:
        self._sinks: list[EventSink] = list(sinks or [])

    def add_sink(self, sink: EventSink) -> None:
        self._sinks.append(sink)

    async def emit(self, event: Event) -> None:
        safe = event.redacted()
        for sink in self._sinks:
            try:
                await sink.emit(safe)
            except Exception as exc:
                _log.warning("event_sink_failed", sink=type(sink).__name__, error=str(exc))

    async def emit_type(self, type_: EventType, **fields: Any) -> Event:
        event = Event(type=type_, **fields)
        await self.emit(event)
        return event


class LoggingEventSink:
    """Sink that writes events to the structured log."""

    async def emit(self, event: Event) -> None:
        _log.info(
            "event",
            type=event.type.value,
            run_id=event.run_id,
            node=event.node,
            checkpoint_seq=event.checkpoint_seq,
        )
