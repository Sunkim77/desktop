"""FastAPI application. Thin handlers; all logic lives in the kernel/services."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any

from agent_os.budgets.governor import BudgetLimits
from agent_os.config import get_settings
from agent_os.errors import AgentOSError, NotFoundError
from agent_os.observability.logging import configure_logging, get_logger
from agent_os.observability.metrics import CONTENT_TYPE, render_latest
from agent_os.observability.tracing import configure_tracing
from agent_os.runtime.kernel import CreateRunRequest, Kernel
from agent_os.runtime.queue import build_queue
from agent_os.runtime.services import RuntimeServices
from agent_os.security import Principal
from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from persistence.database import create_all, session_scope
from persistence.models.core import Run
from persistence.repositories.misc import (
    ApprovalRepository,
    ArtifactRepository,
    EventRepository,
)
from persistence.repositories.runs import RunRepository

from apps.api import deps
from apps.api.schemas import (
    ApprovalView,
    ArtifactView,
    CreateRunBody,
    ErrorResponse,
    EventView,
    GraphView,
    ResolveApprovalBody,
    RunView,
)

_log = get_logger("api")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_json)
    configure_tracing(settings.otel_enabled, settings.otel_endpoint)
    # For SQLite/local, ensure schema exists (production uses Alembic migrations).
    if settings.is_sqlite:
        await create_all()
    services = RuntimeServices.build(settings)
    app.state.services = services
    app.state.kernel = Kernel(services)
    app.state.queue = build_queue(settings.queue_backend)
    _log.info("api_started", graphs=services.registry.list_names())
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="AgentOS",
        version="0.1.0",
        description="A durable, extensible operating system for AI agents.",
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(AgentOSError)
    async def _agentos_error_handler(_request: Request, exc: AgentOSError) -> JSONResponse:
        status = _status_for(exc)
        return JSONResponse(
            status_code=status,
            content=ErrorResponse(
                code=exc.code,
                error_class=exc.error_class.value,
                message=exc.message,
                details=exc.details,
            ).model_dump(),
        )

    _register_routes(app)
    return app


def _status_for(exc: AgentOSError) -> int:
    from agent_os.errors import (
        BudgetExhaustedError,
        ConcurrencyConflict,
        PolicyDeniedError,
        ValidationError,
    )

    if isinstance(exc, NotFoundError):
        return 404
    if isinstance(exc, ValidationError):
        return 422
    if isinstance(exc, PolicyDeniedError):
        return 403
    if isinstance(exc, BudgetExhaustedError):
        return 402
    if isinstance(exc, ConcurrencyConflict):
        return 409
    return 400


def _run_view(run: Run) -> RunView:
    return RunView(
        id=run.id,
        tenant_id=run.tenant_id,
        graph=run.graph,
        graph_version=run.graph_version,
        status=run.status,
        checkpoint_seq=run.checkpoint_seq,
        thread_id=run.thread_id,
        output=run.output,
        error=run.error,
        budget=run.budget,
        created_at=run.created_at.isoformat(),
        updated_at=run.updated_at.isoformat(),
    )


def _register_routes(app: FastAPI) -> None:
    # -- health / readiness ---------------------------------------------
    @app.get("/health", tags=["health"])
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/ready", tags=["health"])
    async def ready(response: Response) -> dict[str, Any]:
        checks: dict[str, str] = {}
        ok = True
        try:
            from sqlalchemy import text

            async with session_scope() as session:
                await session.execute(text("SELECT 1"))
            checks["database"] = "ok"
        except Exception as exc:
            checks["database"] = f"error: {exc}"
            ok = False
        if not ok:
            response.status_code = 503
        return {"ready": ok, "checks": checks}

    @app.get("/metrics", tags=["observability"])
    async def metrics() -> Response:
        return Response(content=render_latest(), media_type=CONTENT_TYPE)

    # -- runs ------------------------------------------------------------
    @app.post("/v1/runs", response_model=RunView, tags=["runs"], status_code=201)
    async def create_run(
        body: CreateRunBody,
        kernel: Kernel = deps.KernelDep,
        principal: Principal = deps.PrincipalDep,
    ) -> RunView:
        if not principal.has("runs:create"):
            raise HTTPException(status_code=403, detail="missing permission runs:create")
        limits = BudgetLimits(**body.budget) if body.budget else None
        run_id = await kernel.create_run(
            CreateRunRequest(
                graph=body.graph,
                graph_version=body.graph_version,
                tenant_id=principal.tenant_id,
                actor=principal.actor,
                thread_id=body.thread_id,
                input=body.input,
                idempotency_key=body.idempotency_key,
                budget_limits=limits,
                deadline_seconds=body.deadline_seconds,
                permissions=principal.permissions,
            )
        )
        if body.mode == "async":
            await app.state.queue.enqueue(run_id)
        else:
            await kernel.execute_run(run_id, permissions=principal.permissions)
        async with session_scope() as session:
            run = await RunRepository(session).get(run_id, principal.tenant_id)
            return _run_view(run)

    @app.get("/v1/runs/{run_id}", response_model=RunView, tags=["runs"])
    async def get_run(run_id: str, principal: Principal = deps.PrincipalDep) -> RunView:
        async with session_scope() as session:
            run = await RunRepository(session).get(run_id, principal.tenant_id)
            return _run_view(run)

    @app.post("/v1/runs/{run_id}/cancel", response_model=RunView, tags=["runs"])
    async def cancel_run(
        run_id: str, kernel: Kernel = deps.KernelDep, principal: Principal = deps.PrincipalDep
    ) -> RunView:
        await kernel.cancel_run(run_id, principal.tenant_id)
        async with session_scope() as session:
            run = await RunRepository(session).get(run_id, principal.tenant_id)
            return _run_view(run)

    @app.post("/v1/runs/{run_id}/resume", response_model=RunView, tags=["runs"])
    async def resume_run(
        run_id: str, kernel: Kernel = deps.KernelDep, principal: Principal = deps.PrincipalDep
    ) -> RunView:
        async with session_scope() as session:
            await RunRepository(session).get(run_id, principal.tenant_id)  # tenant scope check
        await kernel.resume_run(run_id, permissions=principal.permissions)
        async with session_scope() as session:
            run = await RunRepository(session).get(run_id, principal.tenant_id)
            return _run_view(run)

    @app.get("/v1/runs/{run_id}/events", response_model=list[EventView], tags=["runs"])
    async def get_events(run_id: str, principal: Principal = deps.PrincipalDep) -> list[EventView]:
        async with session_scope() as session:
            await RunRepository(session).get(run_id, principal.tenant_id)
            records = await EventRepository(session).list_for_run(run_id)
            return [
                EventView(
                    seq=r.seq,
                    type=r.type,
                    node=r.node,
                    checkpoint_seq=r.checkpoint_seq,
                    ts=r.ts.isoformat(),
                    payload=r.payload,
                )
                for r in records
            ]

    # -- graphs ----------------------------------------------------------
    @app.get("/v1/graphs", response_model=list[GraphView], tags=["graphs"])
    async def list_graphs(services: RuntimeServices = deps.ServicesDep) -> list[GraphView]:
        return [_graph_view(m) for m in services.registry.list_manifests()]

    @app.get("/v1/graphs/{graph_name}", response_model=GraphView, tags=["graphs"])
    async def get_graph(graph_name: str, services: RuntimeServices = deps.ServicesDep) -> GraphView:
        return _graph_view(services.registry.get(graph_name))

    # -- approvals -------------------------------------------------------
    @app.get("/v1/approvals", response_model=list[ApprovalView], tags=["approvals"])
    async def list_approvals(principal: Principal = deps.PrincipalDep) -> list[ApprovalView]:
        async with session_scope() as session:
            approvals = await ApprovalRepository(session).list_pending(principal.tenant_id)
            return [_approval_view(a) for a in approvals]

    @app.post(
        "/v1/approvals/{approval_id}/approve", response_model=ApprovalView, tags=["approvals"]
    )
    async def approve(
        approval_id: str,
        body: ResolveApprovalBody,
        request: Request,
        kernel: Kernel = deps.KernelDep,
        principal: Principal = deps.PrincipalDep,
    ) -> ApprovalView:
        if not principal.has("approvals:resolve"):
            raise HTTPException(status_code=403, detail="missing permission approvals:resolve")
        from agent_os.approvals.service import ApprovalService

        async with session_scope() as session:
            approval = await ApprovalService(session).approve(
                approval_id, body.approver or principal.actor, principal.tenant_id
            )
            run_id = approval.run_id
            view = _approval_view(approval)
        # Resume the run now that approval is granted.
        await kernel.resume_run(run_id, permissions=principal.permissions)
        return view

    @app.post("/v1/approvals/{approval_id}/reject", response_model=ApprovalView, tags=["approvals"])
    async def reject(
        approval_id: str,
        body: ResolveApprovalBody,
        kernel: Kernel = deps.KernelDep,
        principal: Principal = deps.PrincipalDep,
    ) -> ApprovalView:
        if not principal.has("approvals:resolve"):
            raise HTTPException(status_code=403, detail="missing permission approvals:resolve")
        from agent_os.approvals.service import ApprovalService

        async with session_scope() as session:
            approval = await ApprovalService(session).reject(
                approval_id, body.approver or principal.actor, principal.tenant_id
            )
            run_id = approval.run_id
            view = _approval_view(approval)
        await kernel.resume_run(run_id, permissions=principal.permissions)
        return view

    # -- artifacts -------------------------------------------------------
    @app.get("/v1/artifacts/{artifact_id}", response_model=ArtifactView, tags=["artifacts"])
    async def get_artifact(
        artifact_id: str,
        download: bool = Query(default=False),
        principal: Principal = deps.PrincipalDep,
        services: RuntimeServices = deps.ServicesDep,
    ) -> Any:
        async with session_scope() as session:
            art = await ArtifactRepository(session).get(artifact_id, principal.tenant_id)
            if download:
                from agent_os.artifacts.store import ArtifactMeta

                meta = ArtifactMeta(
                    id=art.id,
                    tenant_id=art.tenant_id,
                    run_id=art.run_id,
                    name=art.name,
                    mime_type=art.mime_type,
                    content_hash=art.content_hash,
                    size_bytes=art.size_bytes,
                    uri=art.uri,
                    version=art.version,
                    provenance=art.provenance,
                )
                data = await services.artifact_store.get_bytes(meta)
                return Response(content=data, media_type=art.mime_type)
            return ArtifactView(
                id=art.id,
                tenant_id=art.tenant_id,
                run_id=art.run_id,
                name=art.name,
                mime_type=art.mime_type,
                content_hash=art.content_hash,
                size_bytes=art.size_bytes,
                uri=art.uri,
                version=art.version,
                provenance=art.provenance,
                created_at=art.created_at.isoformat(),
            )


def _graph_view(manifest: Any) -> GraphView:
    return GraphView(
        name=manifest.name,
        version=manifest.version,
        summary=manifest.summary,
        input_schema=manifest.input_model.model_json_schema(),
        output_schema=manifest.output_model.model_json_schema(),
        tools=manifest.tools,
        required_permissions=manifest.required_permissions,
    )


def _approval_view(a: Any) -> ApprovalView:
    return ApprovalView(
        id=a.id,
        run_id=a.run_id,
        status=a.status,
        action_description=a.action_description,
        tool_name=a.tool_name,
        risk_level=a.risk_level,
        policy_reason=a.policy_reason,
        arguments=a.arguments,
        approver=a.approver,
        created_at=a.created_at.isoformat(),
        expires_at=a.expires_at.isoformat() if a.expires_at else None,
    )


app = create_app()


def main() -> None:
    import uvicorn

    settings = get_settings()
    uvicorn.run(
        "apps.api.main:app", host="0.0.0.0", port=8000, log_level=settings.log_level.lower()
    )


if __name__ == "__main__":
    main()
