"""ORM models. PostgreSQL is authoritative; schema is portable to SQLite for tests."""

from __future__ import annotations

from datetime import datetime

from agent_os.observability.clock import new_id
from sqlalchemy import (
    Boolean,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from persistence.models.base import Base, IdStr, PortableJSON, TZDateTime, utc_column


class Tenant(Base):
    __tablename__ = "tenants"
    id: Mapped[str] = mapped_column(IdStr, primary_key=True, default=new_id)
    slug: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(256))
    created_at: Mapped[datetime] = utc_column()


class Run(Base):
    __tablename__ = "runs"

    id: Mapped[str] = mapped_column(IdStr, primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(128), index=True)
    graph: Mapped[str] = mapped_column(String(128), index=True)
    graph_version: Mapped[str] = mapped_column(String(32))
    thread_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    actor: Mapped[str] = mapped_column(String(128), default="unknown")

    status: Mapped[str] = mapped_column(String(32), index=True)
    state_schema_version: Mapped[int] = mapped_column(Integer, default=1)
    checkpoint_version: Mapped[int] = mapped_column(Integer, default=1)
    checkpoint_seq: Mapped[int] = mapped_column(Integer, default=0)

    # Optimistic concurrency control token.
    version: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    input: Mapped[dict] = mapped_column(PortableJSON, default=dict)
    current_state: Mapped[dict] = mapped_column(PortableJSON, default=dict)
    output_ref: Mapped[str | None] = mapped_column(String(256), nullable=True)
    output: Mapped[dict | None] = mapped_column(PortableJSON, nullable=True)
    error: Mapped[dict | None] = mapped_column(PortableJSON, nullable=True)
    budget: Mapped[dict] = mapped_column(PortableJSON, default=dict)

    idempotency_key: Mapped[str | None] = mapped_column(String(256), nullable=True, index=True)
    trace_id: Mapped[str] = mapped_column(String(64), default=new_id)
    deadline_at: Mapped[datetime | None] = mapped_column(TZDateTime, nullable=True)

    created_at: Mapped[datetime] = utc_column()
    updated_at: Mapped[datetime] = utc_column()

    __table_args__ = (
        UniqueConstraint("tenant_id", "idempotency_key", name="uq_run_idempotency"),
        Index("ix_runs_tenant_status", "tenant_id", "status"),
    )


class Checkpoint(Base):
    __tablename__ = "checkpoints"
    id: Mapped[str] = mapped_column(IdStr, primary_key=True, default=new_id)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"), index=True)
    seq: Mapped[int] = mapped_column(Integer)
    node: Mapped[str | None] = mapped_column(String(128), nullable=True)
    status: Mapped[str] = mapped_column(String(32))
    state_schema_version: Mapped[int] = mapped_column(Integer, default=1)
    checkpoint_version: Mapped[int] = mapped_column(Integer, default=1)
    state: Mapped[dict] = mapped_column(PortableJSON, default=dict)
    created_at: Mapped[datetime] = utc_column()
    __table_args__ = (UniqueConstraint("run_id", "seq", name="uq_checkpoint_run_seq"),)


class EventRecord(Base):
    __tablename__ = "events"
    # Global autoincrement sequence gives a stable total order for replay.
    seq: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    id: Mapped[str] = mapped_column(IdStr, default=new_id, unique=True)
    run_id: Mapped[str | None] = mapped_column(String(36), index=True, nullable=True)
    tenant_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    type: Mapped[str] = mapped_column(String(64), index=True)
    node: Mapped[str | None] = mapped_column(String(128), nullable=True)
    checkpoint_seq: Mapped[int | None] = mapped_column(Integer, nullable=True)
    trace_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    payload: Mapped[dict] = mapped_column(PortableJSON, default=dict)
    ts: Mapped[datetime] = utc_column()
    __table_args__ = (Index("ix_events_run_ts", "run_id", "ts"),)


class Approval(Base):
    __tablename__ = "approvals"
    id: Mapped[str] = mapped_column(IdStr, primary_key=True, default=new_id)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"), index=True)
    tenant_id: Mapped[str] = mapped_column(String(128), index=True)
    checkpoint_seq: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(32), default="pending", index=True)
    action_description: Mapped[str] = mapped_column(String(1024))
    tool_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    arguments: Mapped[dict] = mapped_column(PortableJSON, default=dict)
    risk_level: Mapped[str] = mapped_column(String(32), default="medium")
    policy_reason: Mapped[str] = mapped_column(String(512), default="")
    approver: Mapped[str | None] = mapped_column(String(128), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(TZDateTime, nullable=True)
    resolved_at: Mapped[datetime | None] = mapped_column(TZDateTime, nullable=True)
    created_at: Mapped[datetime] = utc_column()


class Artifact(Base):
    __tablename__ = "artifacts"
    id: Mapped[str] = mapped_column(IdStr, primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(128), index=True)
    run_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(256))
    mime_type: Mapped[str] = mapped_column(String(128), default="application/octet-stream")
    content_hash: Mapped[str] = mapped_column(String(80), index=True)
    size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    uri: Mapped[str] = mapped_column(String(1024))
    version: Mapped[int] = mapped_column(Integer, default=1)
    meta: Mapped[dict] = mapped_column(PortableJSON, default=dict)
    provenance: Mapped[dict] = mapped_column(PortableJSON, default=dict)
    created_at: Mapped[datetime] = utc_column()


class ToolExecution(Base):
    __tablename__ = "tool_executions"
    id: Mapped[str] = mapped_column(IdStr, primary_key=True, default=new_id)
    run_id: Mapped[str] = mapped_column(String(36), index=True)
    tenant_id: Mapped[str] = mapped_column(String(128), index=True)
    tool_name: Mapped[str] = mapped_column(String(128), index=True)
    tool_version: Mapped[str] = mapped_column(String(32), default="1.0.0")
    call_id: Mapped[str] = mapped_column(String(64), default=new_id)
    idempotency_key: Mapped[str | None] = mapped_column(String(256), nullable=True)
    side_effect_class: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(32), default="completed")
    input: Mapped[dict] = mapped_column(PortableJSON, default=dict)
    output: Mapped[dict | None] = mapped_column(PortableJSON, nullable=True)
    error: Mapped[dict | None] = mapped_column(PortableJSON, nullable=True)
    created_at: Mapped[datetime] = utc_column()
    __table_args__ = (UniqueConstraint("tenant_id", "idempotency_key", name="uq_tool_idempotency"),)


class PolicyDecisionRecord(Base):
    __tablename__ = "policy_decisions"
    id: Mapped[str] = mapped_column(IdStr, primary_key=True, default=new_id)
    run_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    tenant_id: Mapped[str] = mapped_column(String(128), index=True)
    decision: Mapped[str] = mapped_column(String(32))
    reason_code: Mapped[str] = mapped_column(String(64))
    explanation: Mapped[str] = mapped_column(String(1024), default="")
    policy_version: Mapped[str] = mapped_column(String(32), default="1")
    subject: Mapped[dict] = mapped_column(PortableJSON, default=dict)
    constraints: Mapped[dict] = mapped_column(PortableJSON, default=dict)
    created_at: Mapped[datetime] = utc_column()


class VerificationRecord(Base):
    __tablename__ = "verification_results"
    id: Mapped[str] = mapped_column(IdStr, primary_key=True, default=new_id)
    run_id: Mapped[str] = mapped_column(String(36), index=True)
    node: Mapped[str | None] = mapped_column(String(128), nullable=True)
    passed: Mapped[bool] = mapped_column(Boolean, default=False)
    score: Mapped[float] = mapped_column(Float, default=0.0)
    findings: Mapped[dict] = mapped_column(PortableJSON, default=dict)
    created_at: Mapped[datetime] = utc_column()


class MemoryRecord(Base):
    __tablename__ = "memory_records"
    id: Mapped[str] = mapped_column(IdStr, primary_key=True, default=new_id)
    tenant_id: Mapped[str] = mapped_column(String(128), index=True)
    kind: Mapped[str] = mapped_column(String(32), index=True)  # conversation/episodic/semantic/...
    thread_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    run_id: Mapped[str | None] = mapped_column(String(36), nullable=True, index=True)
    key: Mapped[str | None] = mapped_column(String(256), nullable=True)
    content: Mapped[dict] = mapped_column(PortableJSON, default=dict)
    embedding: Mapped[list | None] = mapped_column(PortableJSON, nullable=True)
    created_at: Mapped[datetime] = utc_column()
    __table_args__ = (Index("ix_memory_tenant_kind", "tenant_id", "kind"),)


class QueueJob(Base):
    __tablename__ = "queue_jobs"
    id: Mapped[str] = mapped_column(IdStr, primary_key=True, default=new_id)
    run_id: Mapped[str] = mapped_column(String(36), index=True)
    status: Mapped[str] = mapped_column(String(32), default="pending", index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    lease_owner: Mapped[str | None] = mapped_column(String(128), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(TZDateTime, nullable=True)
    available_at: Mapped[datetime] = utc_column()
    created_at: Mapped[datetime] = utc_column()


__all__ = [
    "Approval",
    "Artifact",
    "Checkpoint",
    "EventRecord",
    "MemoryRecord",
    "PolicyDecisionRecord",
    "QueueJob",
    "Run",
    "Tenant",
    "ToolExecution",
    "VerificationRecord",
]
