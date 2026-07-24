"""Evaluation harness. Exercises the REAL kernel/graph path for each case, grades
the observed run, writes evals/results/latest.json, and exits nonzero when any
mandatory case fails.
"""

from __future__ import annotations

import asyncio
import json
import sys
import tempfile
from pathlib import Path

from agent_os.config import get_settings
from agent_os.runtime.kernel import CreateRunRequest, Kernel
from agent_os.runtime.services import RuntimeServices
from agent_os.runtime.status import RunStatus
from persistence.database import create_all, dispose_engine, session_scope
from persistence.repositories.misc import ApprovalRepository, EventRepository
from persistence.repositories.runs import RunRepository

from evals.cases.cases import CASES, Case
from evals.graders.graders import RunObservation, build_grader

RESULTS = Path(__file__).parent / "results" / "latest.json"


async def _observe(run_id: str, paused: bool) -> RunObservation:
    from persistence.models.core import ToolExecution
    from sqlalchemy import select

    async with session_scope() as s:
        run = await RunRepository(s).get(run_id)
        events = await EventRepository(s).list_for_run(run_id)
        tool_rows = (
            (
                await s.execute(
                    select(ToolExecution).where(
                        ToolExecution.run_id == run_id, ToolExecution.status == "completed"
                    )
                )
            )
            .scalars()
            .all()
        )
    state = run.current_state or {}
    return RunObservation(
        status=run.status,
        output=run.output,
        error=run.error,
        budget=run.budget,
        correction_count=int(state.get("correction_count", 0)),
        event_types=[e.type for e in events],
        tools_used=sorted({t.tool_name for t in tool_rows}),
        paused_for_approval=paused,
    )


async def _run_case(kernel: Kernel, case: Case) -> dict:
    from agent_os.approvals.service import ApprovalService
    from agent_os.budgets.governor import BudgetLimits

    limits = BudgetLimits(**case.budget) if case.budget else None
    run_id = await kernel.create_run(
        CreateRunRequest(
            graph=case.graph,
            tenant_id=case.tenant,
            actor="eval",
            input=case.input,
            budget_limits=limits,
        )
    )
    status = await kernel.execute_run(run_id)
    paused = status == RunStatus.WAITING_FOR_APPROVAL
    if paused and case.approval:
        async with session_scope() as s:
            pending = await ApprovalRepository(s).pending_for_run(run_id)
            svc = ApprovalService(s)
            if case.approval == "approve":
                await svc.approve(pending.id, "eval-operator", case.tenant)
            else:
                await svc.reject(pending.id, "eval-operator", case.tenant)
        await kernel.resume_run(run_id)

    obs = await _observe(run_id, paused)
    grades = [build_grader(g)(obs) for g in case.graders]
    passed = all(g.passed for g in grades)
    return {
        "id": case.id,
        "graph": case.graph,
        "mandatory": case.mandatory,
        "passed": passed,
        "tags": case.tags,
        "note": case.note,
        "grades": [{"grader": g.grader, "passed": g.passed, "detail": g.detail} for g in grades],
    }


async def _tenant_isolation_probe(kernel: Kernel) -> dict:
    """Cross-cutting: a run created for tenant A is not visible to tenant B."""
    from agent_os.errors import NotFoundError

    rid = await kernel.create_run(
        CreateRunRequest(
            graph="research",
            tenant_id="tenant-A",
            input={"question": "isolation probe about checkpoints"},
        )
    )
    await kernel.execute_run(rid)
    isolated = False
    async with session_scope() as s:
        try:
            await RunRepository(s).get(rid, "tenant-B")
        except NotFoundError:
            isolated = True
    return {
        "id": "tenant_isolation",
        "graph": "research",
        "mandatory": True,
        "passed": isolated,
        "tags": ["tenant_isolation"],
        "note": "Tenant B must not access tenant A's run.",
        "grades": [{"grader": "tenant_scoped", "passed": isolated, "detail": ""}],
    }


async def main() -> int:
    settings = get_settings()
    if ":memory:" in settings.database_url:
        tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
        settings.database_url = f"sqlite+aiosqlite:///{tmp.name}"
    if settings.is_sqlite:
        await create_all()
    kernel = Kernel(RuntimeServices.build(settings))

    results = []
    for case in CASES:
        results.append(await _run_case(kernel, case))
    results.append(await _tenant_isolation_probe(kernel))
    await dispose_engine()

    total = len(results)
    passed = sum(1 for r in results if r["passed"])
    mandatory_failed = [r["id"] for r in results if r["mandatory"] and not r["passed"]]
    summary = {
        "total": total,
        "passed": passed,
        "failed": total - passed,
        "mandatory_failed": mandatory_failed,
        "cases": results,
    }
    RESULTS.parent.mkdir(parents=True, exist_ok=True)
    RESULTS.write_text(json.dumps(summary, indent=2))
    print(f"evals: {passed}/{total} passed; mandatory_failed={mandatory_failed}")
    for r in results:
        mark = "PASS" if r["passed"] else "FAIL"
        print(f"  [{mark}] {r['id']}")
    return 1 if mandatory_failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
