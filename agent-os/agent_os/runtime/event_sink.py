"""Session-bound event sink. Events persist in the same transaction as the
checkpoint that produced them, so observability is atomic with state — but sink
errors are still swallowed by the EventEmitter so they cannot break the workflow.
"""

from __future__ import annotations

from persistence.repositories.misc import EventRepository
from sqlalchemy.ext.asyncio import AsyncSession

from agent_os.observability.events import Event, EventEmitter, LoggingEventSink
from agent_os.observability.metrics import (
    model_requests_total,
    model_tokens_total,
    nodes_total,
    tool_calls_total,
)


class DBEventSink:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def emit(self, event: Event) -> None:
        # Persist inside a SAVEPOINT so a write failure rolls back only this event,
        # never the surrounding checkpoint transaction (observability must not
        # corrupt the workflow).
        async with self.session.begin_nested():
            await EventRepository(self.session).append(
                run_id=event.run_id,
                tenant_id=event.tenant_id,
                type=event.type.value,
                node=event.node,
                checkpoint_seq=event.checkpoint_seq,
                trace_id=event.trace_id,
                payload=event.payload,
                ts=event.ts,
            )
        _update_metrics(event)


def _update_metrics(event: Event) -> None:
    try:
        t = event.type.value
        if t == "node.completed":
            nodes_total.labels(event.graph or "?", event.node or "?", "completed").inc()
        elif t == "node.failed":
            nodes_total.labels(event.graph or "?", event.node or "?", "failed").inc()
        elif t == "model.completed":
            model_requests_total.labels(event.payload.get("provider", "?"), "ok").inc()
            model_tokens_total.labels(event.payload.get("provider", "?")).inc(
                event.payload.get("tokens", 0)
            )
        elif t == "model.failed":
            model_requests_total.labels("?", "error").inc()
        elif t == "tool.completed":
            tool_calls_total.labels(event.payload.get("tool", "?"), "ok").inc()
        elif t == "tool.failed":
            tool_calls_total.labels(event.payload.get("tool", "?"), "error").inc()
    except Exception:
        pass


def make_emitter(session: AsyncSession) -> EventEmitter:
    return EventEmitter([DBEventSink(session), LoggingEventSink()])
