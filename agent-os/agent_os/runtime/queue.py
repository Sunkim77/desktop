"""Reliable job queue abstraction.

Delivery semantics: AT-LEAST-ONCE. A job is leased (not deleted) while a worker
runs it; the lease expires so an abandoned job is re-delivered and recovered.
Run execution is idempotent (checkpoint cursor + tool idempotency keys), so
at-least-once delivery is safe.

Two backends:
  - MemoryJobQueue: single-process, for local/dev and tests.
  - DBJobQueue: durable leases via the ``queue_jobs`` table (works on SQLite and
    PostgreSQL; production uses SELECT ... FOR UPDATE SKIP LOCKED semantics on PG).
Redis is used for cross-process locks in production; the DB queue is the default
durable backend so the system runs without Redis locally.
"""

from __future__ import annotations

import asyncio
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import timedelta

from persistence.database import session_scope
from persistence.models.core import QueueJob
from sqlalchemy import select, update

from agent_os.observability.clock import new_id, utcnow


@dataclass
class Lease:
    job_id: str
    run_id: str
    owner: str


class JobQueue(ABC):
    @abstractmethod
    async def enqueue(self, run_id: str) -> str: ...

    @abstractmethod
    async def lease(self, owner: str, lease_seconds: int) -> Lease | None: ...

    @abstractmethod
    async def complete(self, job_id: str) -> None: ...

    @abstractmethod
    async def release(self, job_id: str, *, delay_seconds: float = 0.0) -> None: ...

    @abstractmethod
    async def recover_abandoned(self) -> int: ...


class MemoryJobQueue(JobQueue):
    def __init__(self) -> None:
        self._jobs: dict[str, dict] = {}
        self._lock = asyncio.Lock()

    async def enqueue(self, run_id: str) -> str:
        job_id = new_id()
        async with self._lock:
            self._jobs[job_id] = {
                "run_id": run_id,
                "status": "pending",
                "lease_owner": None,
                "lease_expires_at": None,
                "available_at": utcnow(),
                "attempts": 0,
            }
        return job_id

    async def lease(self, owner: str, lease_seconds: int) -> Lease | None:
        now = utcnow()
        async with self._lock:
            for job_id, job in self._jobs.items():
                if job["status"] in ("pending", "leased") and job["available_at"] <= now:
                    if (
                        job["status"] == "leased"
                        and job["lease_expires_at"]
                        and job["lease_expires_at"] > now
                    ):
                        continue
                    job["status"] = "leased"
                    job["lease_owner"] = owner
                    job["lease_expires_at"] = now + timedelta(seconds=lease_seconds)
                    job["attempts"] += 1
                    return Lease(job_id=job_id, run_id=job["run_id"], owner=owner)
        return None

    async def complete(self, job_id: str) -> None:
        async with self._lock:
            if job_id in self._jobs:
                self._jobs[job_id]["status"] = "completed"

    async def release(self, job_id: str, *, delay_seconds: float = 0.0) -> None:
        async with self._lock:
            job = self._jobs.get(job_id)
            if job:
                job["status"] = "pending"
                job["lease_owner"] = None
                job["lease_expires_at"] = None
                job["available_at"] = utcnow() + timedelta(seconds=delay_seconds)

    async def recover_abandoned(self) -> int:
        now = utcnow()
        recovered = 0
        async with self._lock:
            for job in self._jobs.values():
                if (
                    job["status"] == "leased"
                    and job["lease_expires_at"]
                    and job["lease_expires_at"] < now
                ):
                    job["status"] = "pending"
                    job["lease_owner"] = None
                    recovered += 1
        return recovered


class DBJobQueue(JobQueue):
    """Durable queue backed by ``queue_jobs``. Leases are rows with an owner and
    an expiry; recovery reclaims expired leases."""

    async def enqueue(self, run_id: str) -> str:
        async with session_scope() as session:
            job = QueueJob(run_id=run_id, status="pending", available_at=utcnow())
            session.add(job)
            await session.flush()
            return job.id

    async def lease(self, owner: str, lease_seconds: int) -> Lease | None:
        now = utcnow()
        async with session_scope() as session:
            # Candidate: pending, or leased-but-expired, and available.
            stmt = (
                select(QueueJob)
                .where(
                    QueueJob.status.in_(["pending", "leased"]),
                    QueueJob.available_at <= now,
                )
                .order_by(QueueJob.created_at)
                .limit(10)
            )
            candidates = list((await session.execute(stmt)).scalars().all())
            for job in candidates:
                if job.status == "leased" and job.lease_expires_at and job.lease_expires_at > now:
                    continue
                # Atomic claim guarded by current status/owner (optimistic).
                claim = (
                    update(QueueJob)
                    .where(
                        QueueJob.id == job.id,
                        QueueJob.status == job.status,
                        QueueJob.lease_owner.is_(job.lease_owner),
                    )
                    .values(
                        status="leased",
                        lease_owner=owner,
                        lease_expires_at=now + timedelta(seconds=lease_seconds),
                        attempts=job.attempts + 1,
                    )
                    .execution_options(synchronize_session=False)
                )
                result = await session.execute(claim)
                if result.rowcount == 1:  # type: ignore[attr-defined]
                    return Lease(job_id=job.id, run_id=job.run_id, owner=owner)
        return None

    async def complete(self, job_id: str) -> None:
        async with session_scope() as session:
            await session.execute(
                update(QueueJob)
                .where(QueueJob.id == job_id)
                .values(status="completed", lease_owner=None)
                .execution_options(synchronize_session=False)
            )

    async def release(self, job_id: str, *, delay_seconds: float = 0.0) -> None:
        async with session_scope() as session:
            await session.execute(
                update(QueueJob)
                .where(QueueJob.id == job_id)
                .values(
                    status="pending",
                    lease_owner=None,
                    lease_expires_at=None,
                    available_at=utcnow() + timedelta(seconds=delay_seconds),
                )
                .execution_options(synchronize_session=False)
            )

    async def recover_abandoned(self) -> int:
        now = utcnow()
        async with session_scope() as session:
            result = await session.execute(
                update(QueueJob)
                .where(QueueJob.status == "leased", QueueJob.lease_expires_at < now)
                .values(status="pending", lease_owner=None)
                .execution_options(synchronize_session=False)
            )
            return int(result.rowcount or 0)  # type: ignore[attr-defined]


def build_queue(backend: str) -> JobQueue:
    if backend == "memory":
        return MemoryJobQueue()
    return DBJobQueue()
