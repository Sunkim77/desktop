"""Run repository. Enforces optimistic concurrency control and tenant scoping."""

from __future__ import annotations

from typing import Any

from agent_os.errors import ConcurrencyConflict, NotFoundError
from agent_os.observability.clock import utcnow
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from persistence.models.core import Run


class RunRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(self, **fields: Any) -> Run:
        run = Run(**fields)
        self.session.add(run)
        await self.session.flush()
        return run

    async def get(self, run_id: str, tenant_id: str | None = None) -> Run:
        run = await self.session.get(Run, run_id)
        if run is None:
            raise NotFoundError(f"Run {run_id} not found", code="run_not_found")
        if tenant_id is not None and run.tenant_id != tenant_id:
            # Tenant isolation: do not reveal existence across tenants.
            raise NotFoundError(f"Run {run_id} not found", code="run_not_found")
        return run

    async def find_by_idempotency(self, tenant_id: str, key: str) -> Run | None:
        stmt = select(Run).where(Run.tenant_id == tenant_id, Run.idempotency_key == key)
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def list_for_tenant(
        self, tenant_id: str, *, status: str | None = None, limit: int = 50, offset: int = 0
    ) -> list[Run]:
        stmt = select(Run).where(Run.tenant_id == tenant_id)
        if status:
            stmt = stmt.where(Run.status == status)
        stmt = stmt.order_by(Run.created_at.desc()).limit(limit).offset(offset)
        return list((await self.session.execute(stmt)).scalars().all())

    async def update_optimistic(self, run: Run, changes: dict[str, Any]) -> Run:
        """Apply changes guarded by the version token. Raises ConcurrencyConflict
        if another writer bumped the version since ``run`` was loaded."""
        expected = run.version
        changes = {**changes, "version": expected + 1, "updated_at": utcnow()}
        stmt = (
            update(Run)
            .where(Run.id == run.id, Run.version == expected)
            .values(**changes)
            .execution_options(synchronize_session=False)
        )
        result = await self.session.execute(stmt)
        if result.rowcount == 0:  # type: ignore[attr-defined]
            raise ConcurrencyConflict(
                f"Run {run.id} was modified concurrently",
                details={"run_id": run.id, "expected_version": expected},
            )
        for k, v in changes.items():
            setattr(run, k, v)
        return run
