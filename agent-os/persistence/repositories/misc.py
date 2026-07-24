"""Repositories for checkpoints, events, approvals, artifacts, tool executions,
policy decisions, verification results, and memory. All tenant-scoped where the
record carries a tenant.
"""

from __future__ import annotations

from typing import Any

from agent_os.errors import NotFoundError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from persistence.models.core import (
    Approval,
    Artifact,
    Checkpoint,
    EventRecord,
    MemoryRecord,
    PolicyDecisionRecord,
    ToolExecution,
    VerificationRecord,
)


class CheckpointRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def save(self, **fields: Any) -> Checkpoint:
        cp = Checkpoint(**fields)
        self.session.add(cp)
        await self.session.flush()
        return cp

    async def latest(self, run_id: str) -> Checkpoint | None:
        stmt = (
            select(Checkpoint)
            .where(Checkpoint.run_id == run_id)
            .order_by(Checkpoint.seq.desc())
            .limit(1)
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def list_for_run(self, run_id: str) -> list[Checkpoint]:
        stmt = select(Checkpoint).where(Checkpoint.run_id == run_id).order_by(Checkpoint.seq)
        return list((await self.session.execute(stmt)).scalars().all())


class EventRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def append(self, **fields: Any) -> EventRecord:
        rec = EventRecord(**fields)
        self.session.add(rec)
        await self.session.flush()
        return rec

    async def list_for_run(self, run_id: str, limit: int = 500) -> list[EventRecord]:
        stmt = (
            select(EventRecord)
            .where(EventRecord.run_id == run_id)
            .order_by(EventRecord.seq)
            .limit(limit)
        )
        return list((await self.session.execute(stmt)).scalars().all())


class ApprovalRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(self, **fields: Any) -> Approval:
        ap = Approval(**fields)
        self.session.add(ap)
        await self.session.flush()
        return ap

    async def get(self, approval_id: str, tenant_id: str | None = None) -> Approval:
        ap = await self.session.get(Approval, approval_id)
        if ap is None or (tenant_id is not None and ap.tenant_id != tenant_id):
            raise NotFoundError(f"Approval {approval_id} not found", code="approval_not_found")
        return ap

    async def list_pending(self, tenant_id: str, limit: int = 100) -> list[Approval]:
        stmt = (
            select(Approval)
            .where(Approval.tenant_id == tenant_id, Approval.status == "pending")
            .order_by(Approval.created_at)
            .limit(limit)
        )
        return list((await self.session.execute(stmt)).scalars().all())

    async def pending_for_run(self, run_id: str) -> Approval | None:
        stmt = (
            select(Approval)
            .where(Approval.run_id == run_id, Approval.status == "pending")
            .order_by(Approval.created_at.desc())
            .limit(1)
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()


class ArtifactRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(self, **fields: Any) -> Artifact:
        art = Artifact(**fields)
        self.session.add(art)
        await self.session.flush()
        return art

    async def get(self, artifact_id: str, tenant_id: str | None = None) -> Artifact:
        art = await self.session.get(Artifact, artifact_id)
        if art is None or (tenant_id is not None and art.tenant_id != tenant_id):
            raise NotFoundError(f"Artifact {artifact_id} not found", code="artifact_not_found")
        return art


class ToolExecutionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def find_by_idempotency(self, tenant_id: str, key: str) -> ToolExecution | None:
        stmt = select(ToolExecution).where(
            ToolExecution.tenant_id == tenant_id, ToolExecution.idempotency_key == key
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def create(self, **fields: Any) -> ToolExecution:
        rec = ToolExecution(**fields)
        self.session.add(rec)
        await self.session.flush()
        return rec


class PolicyDecisionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def record(self, **fields: Any) -> PolicyDecisionRecord:
        rec = PolicyDecisionRecord(**fields)
        self.session.add(rec)
        await self.session.flush()
        return rec

    async def list_for_run(self, run_id: str) -> list[PolicyDecisionRecord]:
        stmt = select(PolicyDecisionRecord).where(PolicyDecisionRecord.run_id == run_id)
        return list((await self.session.execute(stmt)).scalars().all())


class VerificationRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def record(self, **fields: Any) -> VerificationRecord:
        rec = VerificationRecord(**fields)
        self.session.add(rec)
        await self.session.flush()
        return rec

    async def list_for_run(self, run_id: str) -> list[VerificationRecord]:
        stmt = select(VerificationRecord).where(VerificationRecord.run_id == run_id)
        return list((await self.session.execute(stmt)).scalars().all())


class MemoryRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def add(self, **fields: Any) -> MemoryRecord:
        rec = MemoryRecord(**fields)
        self.session.add(rec)
        await self.session.flush()
        return rec

    async def list(
        self,
        tenant_id: str,
        *,
        kind: str | None = None,
        thread_id: str | None = None,
        limit: int = 100,
    ) -> list[MemoryRecord]:
        stmt = select(MemoryRecord).where(MemoryRecord.tenant_id == tenant_id)
        if kind:
            stmt = stmt.where(MemoryRecord.kind == kind)
        if thread_id:
            stmt = stmt.where(MemoryRecord.thread_id == thread_id)
        stmt = stmt.order_by(MemoryRecord.created_at).limit(limit)
        return list((await self.session.execute(stmt)).scalars().all())

    async def delete_for_tenant(self, tenant_id: str, kind: str | None = None) -> int:
        stmt = select(MemoryRecord).where(MemoryRecord.tenant_id == tenant_id)
        if kind:
            stmt = stmt.where(MemoryRecord.kind == kind)
        rows = list((await self.session.execute(stmt)).scalars().all())
        for r in rows:
            await self.session.delete(r)
        return len(rows)

    async def count(self, tenant_id: str, kind: str | None = None) -> int:
        stmt = (
            select(func.count())
            .select_from(MemoryRecord)
            .where(MemoryRecord.tenant_id == tenant_id)
        )
        if kind:
            stmt = stmt.where(MemoryRecord.kind == kind)
        return int((await self.session.execute(stmt)).scalar_one())
