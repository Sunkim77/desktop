"""Append-only audit logging."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import AuditEvent


def record(
    session: Session,
    kind: str,
    message: str,
    *,
    run_id: str | None = None,
    data: dict | None = None,
) -> AuditEvent:
    """Append an audit event. Never updates or deletes existing events."""
    event = AuditEvent(kind=kind, message=message, run_id=run_id, data=data)
    session.add(event)
    session.flush()
    return event


def for_run(session: Session, run_id: str) -> list[AuditEvent]:
    stmt = (
        select(AuditEvent)
        .where(AuditEvent.run_id == run_id)
        .order_by(AuditEvent.created_at.asc())
    )
    return list(session.execute(stmt).scalars())
