"""AgentOS CLI. Operator tooling: run graphs, inspect events, resolve approvals."""

from __future__ import annotations

import asyncio
import json

import typer
from agent_os.config import get_settings
from agent_os.observability.logging import configure_logging
from agent_os.runtime.kernel import CreateRunRequest, Kernel
from agent_os.runtime.services import RuntimeServices
from persistence.database import create_all, dispose_engine, session_scope
from persistence.repositories.misc import ApprovalRepository, EventRepository
from persistence.repositories.runs import RunRepository

app = typer.Typer(help="AgentOS command-line interface", no_args_is_help=True)


async def _bootstrap() -> Kernel:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)
    if settings.is_sqlite:
        await create_all()
    return Kernel(RuntimeServices.build(settings))


@app.command()
def graphs() -> None:
    """List registered graphs."""

    async def _run() -> None:
        kernel = await _bootstrap()
        for m in kernel.services.registry.list_manifests():
            typer.echo(f"{m.name} v{m.version} — {m.summary}")
        await dispose_engine()

    asyncio.run(_run())


@app.command()
def run(
    graph: str,
    input_json: str = typer.Option("{}", "--input", help="Run input as JSON"),
    tenant: str = "default",
    actor: str = "cli-user",
    mode: str = typer.Option("inline", help="inline | async"),
) -> None:
    """Create and (inline) execute a run; prints the final run as JSON."""

    async def _run() -> None:
        kernel = await _bootstrap()
        run_id = await kernel.create_run(
            CreateRunRequest(
                graph=graph, tenant_id=tenant, actor=actor, input=json.loads(input_json)
            )
        )
        if mode == "inline":
            await kernel.execute_run(run_id)
        async with session_scope() as s:
            r = await RunRepository(s).get(run_id, tenant)
            typer.echo(
                json.dumps(
                    {"id": r.id, "status": r.status, "output": r.output, "error": r.error},
                    indent=2,
                )
            )
        await dispose_engine()

    asyncio.run(_run())


@app.command()
def events(run_id: str, tenant: str = "default") -> None:
    """Replay the operational event history of a run in order."""

    async def _run() -> None:
        await _bootstrap()
        async with session_scope() as s:
            recs = await EventRepository(s).list_for_run(run_id)
            for r in recs:
                typer.echo(
                    f"[{r.seq:>4}] {r.ts.isoformat()} {r.type:<24} "
                    f"node={r.node or '-'} cp={r.checkpoint_seq}"
                )
        await dispose_engine()

    asyncio.run(_run())


@app.command()
def approvals(tenant: str = "default") -> None:
    """List pending approvals."""

    async def _run() -> None:
        await _bootstrap()
        async with session_scope() as s:
            pend = await ApprovalRepository(s).list_pending(tenant)
            for a in pend:
                typer.echo(f"{a.id} run={a.run_id} risk={a.risk_level} :: {a.action_description}")
        await dispose_engine()

    asyncio.run(_run())


@app.command()
def approve(
    approval_id: str, approver: str = "cli-operator", tenant: str = "default", reject: bool = False
) -> None:
    """Approve or reject a pending approval and resume the run."""

    async def _run() -> None:
        kernel = await _bootstrap()
        from agent_os.approvals.service import ApprovalService

        async with session_scope() as s:
            svc = ApprovalService(s)
            approval = (
                await svc.reject(approval_id, approver, tenant)
                if reject
                else await svc.approve(approval_id, approver, tenant)
            )
            run_id = approval.run_id
        status = await kernel.resume_run(run_id)
        typer.echo(f"resumed run {run_id} -> {status.value}")
        await dispose_engine()

    asyncio.run(_run())


if __name__ == "__main__":
    app()
