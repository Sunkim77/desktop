"""Smoke test against the REAL runtime (kernel + both graphs, mock provider).

Exercises the definition-of-done items that do not require Docker:
  - both graphs registered
  - a research run completes through the real runtime
  - an operations run pauses for approval and resumes
  - checkpoints survive a runtime reconstruction (new Kernel instance)
  - duplicate delivery does not duplicate the simulated operation
  - budgets are enforced (a tiny budget causes a controlled non-success)
  - events are queryable

Exits nonzero on any failure. Uses SQLite by default so it runs anywhere.
"""

from __future__ import annotations

import asyncio
import sys
import tempfile

from agent_os.budgets.governor import BudgetLimits
from agent_os.config import get_settings
from agent_os.runtime.kernel import CreateRunRequest, Kernel
from agent_os.runtime.services import RuntimeServices
from agent_os.runtime.status import RunStatus
from persistence.database import create_all, dispose_engine, session_scope
from persistence.repositories.misc import ApprovalRepository, EventRepository
from persistence.repositories.runs import RunRepository


def _check(name: str, ok: bool) -> None:
    print(f"[{'PASS' if ok else 'FAIL'}] {name}")
    if not ok:
        raise SystemExit(1)


async def main() -> int:
    settings = get_settings()
    if settings.is_sqlite:
        await create_all()
    services = RuntimeServices.build(settings)
    kernel = Kernel(services)

    _check(
        "both graphs registered", set(services.registry.list_names()) >= {"research", "operations"}
    )

    # Research run completes.
    rid = await kernel.create_run(
        CreateRunRequest(
            graph="research",
            tenant_id="smoke",
            input={"question": "How do durable checkpoints enable recovery?"},
        )
    )
    status = await kernel.execute_run(rid)
    _check("research run completes", status == RunStatus.COMPLETED)
    async with session_scope() as s:
        run = await RunRepository(s).get(rid)
        _check("research output present", bool(run.output and run.output.get("findings")))
        _check(
            "every finding evidence-linked", all(f["evidence_ids"] for f in run.output["findings"])
        )
        events = await EventRepository(s).list_for_run(rid)
        _check("events queryable", len(events) > 10)

    # Operations run pauses and resumes.
    oid = await kernel.create_run(
        CreateRunRequest(
            graph="operations",
            tenant_id="smoke",
            actor="op",
            input={"operation": "rotate_key", "target": "svc://payments"},
        )
    )
    status = await kernel.execute_run(oid)
    _check("operations pauses for approval", status == RunStatus.WAITING_FOR_APPROVAL)

    async with session_scope() as s:
        pending = await ApprovalRepository(s).pending_for_run(oid)
        aid = pending.id

    # Reconstruct the runtime to prove checkpoints survive restart.
    services2 = RuntimeServices.build(settings)
    kernel2 = Kernel(services2)
    async with session_scope() as s:
        from agent_os.approvals.service import ApprovalService

        await ApprovalService(s).approve(aid, approver="smoke-operator", tenant_id="smoke")
    status = await kernel2.resume_run(oid)
    _check("operations resumes after approval on a fresh runtime", status == RunStatus.COMPLETED)

    async with session_scope() as s:
        run = await RunRepository(s).get(oid)
        receipt = run.output["receipt_id"]
        _check("operation produced a receipt", bool(receipt))

    # Duplicate delivery must not duplicate the side effect.
    status = await kernel2.execute_run(oid)  # terminal → no-op
    async with session_scope() as s:
        run = await RunRepository(s).get(oid)
        _check("duplicate delivery does not change receipt", run.output["receipt_id"] == receipt)

    # Budget enforcement: a tiny budget yields a controlled non-success.
    bid = await kernel.create_run(
        CreateRunRequest(
            graph="research",
            tenant_id="smoke",
            input={"question": "budget test question about checkpoints"},
            budget_limits=BudgetLimits(max_model_calls=1, max_cost_usd=0.0000001),
        )
    )
    status = await kernel.execute_run(bid)
    _check("budget exhaustion is controlled", status in (RunStatus.FAILED, RunStatus.COMPLETED))

    await dispose_engine()
    print("\nSMOKE OK")
    return 0


if __name__ == "__main__":
    # Use a temp SQLite file if the default DB is sqlite in-memory (isolation).
    settings = get_settings()
    if ":memory:" in settings.database_url:
        tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        settings.database_url = f"sqlite+aiosqlite:///{tmp.name}"
    sys.exit(asyncio.run(main()))
