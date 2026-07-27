"""FastAPI surface for the control plane.

The HTTP layer is thin: it validates request shape, delegates to
:class:`control_plane.service.ControlPlane`, and maps control-plane errors to
status codes. All state ownership lives in the service, not here.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import Body, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from .factory import build_control_plane
from .service import LeaseError, NotFoundError
from .spec import SpecError

app = FastAPI(title="Durable Agent Control Plane", version="0.1.0")
plane = build_control_plane()


class LeaseRequest(BaseModel):
    limit: int = Field(default=1, ge=1, le=256)


class CompleteRequest(BaseModel):
    output: dict[str, Any]
    evidence: dict[str, Any] | None = None


class FailRequest(BaseModel):
    error: str


def _require_worker(worker_id: str | None) -> str:
    if not worker_id:
        raise HTTPException(status_code=400, detail="x-worker-id header is required")
    return worker_id


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/v1/runs", status_code=201)
def create_run(spec: dict[str, Any] = Body(...)) -> dict[str, Any]:
    try:
        run = plane.create_run(spec)
    except SpecError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return asdict(run)


@app.get("/v1/runs/{run_id}")
def get_run(run_id: str) -> dict[str, Any]:
    try:
        return asdict(plane.get_run(run_id))
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/v1/runs/{run_id}/events")
def get_events(run_id: str) -> dict[str, Any]:
    try:
        return {"events": plane.list_events(run_id)}
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/v1/runs/{run_id}/lease")
def lease(
    run_id: str,
    request: LeaseRequest = Body(default=LeaseRequest()),
    x_worker_id: str | None = Header(default=None),
) -> dict[str, Any]:
    worker_id = _require_worker(x_worker_id)
    try:
        leased = plane.lease(run_id, worker_id, limit=request.limit)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"leased": [asdict(node) for node in leased]}


@app.post("/v1/runs/{run_id}/nodes/{node_key}/complete")
def complete(
    run_id: str,
    node_key: str,
    request: CompleteRequest,
    x_worker_id: str | None = Header(default=None),
) -> dict[str, Any]:
    worker_id = _require_worker(x_worker_id)
    try:
        result = plane.complete(
            run_id, node_key, worker_id, request.output, request.evidence
        )
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except LeaseError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return asdict(result)


@app.post("/v1/runs/{run_id}/nodes/{node_key}/fail")
def fail(
    run_id: str,
    node_key: str,
    request: FailRequest,
    x_worker_id: str | None = Header(default=None),
) -> dict[str, Any]:
    worker_id = _require_worker(x_worker_id)
    try:
        result = plane.fail(run_id, node_key, worker_id, request.error)
    except NotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except LeaseError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return asdict(result)
