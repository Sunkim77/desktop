"""HTTP routes for runs, approvals, memory, and audit."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from .. import audit as audit_log
from .. import memory as memory_store
from ..db import get_session
from ..models import Approval, MemoryItem, Run
from ..schemas import (
    ApprovalDecision,
    AuditEventOut,
    MemoryCreate,
    MemoryItemOut,
    RunCreate,
    RunDetail,
    RunOut,
)
from ..workflow import WorkflowEngine

router = APIRouter(prefix="/v1", tags=["company-os"])


def _get_run_or_404(session: Session, run_id: str) -> Run:
    run = session.get(Run, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f"Run '{run_id}' not found")
    return run


@router.post("/runs", response_model=RunDetail, status_code=201)
def create_run(payload: RunCreate, session: Session = Depends(get_session)) -> Run:
    """Create and execute a run up to the approval gate (or completion)."""
    run = Run(
        objective=payload.objective,
        department=payload.department.value,
        risk_level=payload.risk_level.value,
    )
    session.add(run)
    session.flush()
    audit_log.record(session, "run.created", "Run created", run_id=run.id)

    engine = WorkflowEngine(session)
    engine.start(run)
    session.commit()
    session.refresh(run)
    return run


@router.get("/runs", response_model=list[RunOut])
def list_runs(
    session: Session = Depends(get_session),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> list[Run]:
    stmt = select(Run).order_by(Run.created_at.desc()).limit(limit).offset(offset)
    return list(session.execute(stmt).scalars())


@router.get("/runs/{run_id}", response_model=RunDetail)
def get_run(run_id: str, session: Session = Depends(get_session)) -> Run:
    return _get_run_or_404(session, run_id)


@router.post("/runs/{run_id}/approve", response_model=RunDetail)
def approve_run(
    run_id: str,
    decision: ApprovalDecision,
    session: Session = Depends(get_session),
) -> Run:
    """Record a human decision and resume a paused run."""
    run = _get_run_or_404(session, run_id)
    if run.status != "awaiting_approval":
        raise HTTPException(
            status_code=409,
            detail=f"Run is not awaiting approval (status={run.status}).",
        )

    approval = Approval(
        run_id=run.id,
        approved=decision.approved,
        comment=decision.comment,
        decided_by=decision.decided_by,
    )
    session.add(approval)
    session.flush()

    engine = WorkflowEngine(session)
    engine.resume_after_approval(run, approved=decision.approved, comment=decision.comment)
    session.commit()
    session.refresh(run)
    return run


@router.get("/runs/{run_id}/audit", response_model=list[AuditEventOut])
def get_run_audit(run_id: str, session: Session = Depends(get_session)):
    _get_run_or_404(session, run_id)
    return audit_log.for_run(session, run_id)


# -- Memory ---------------------------------------------------------------


@router.post("/memory", response_model=MemoryItemOut, status_code=201)
def add_memory(payload: MemoryCreate, session: Session = Depends(get_session)) -> MemoryItem:
    item = memory_store.remember(
        session,
        payload.content,
        namespace=payload.namespace,
        key=payload.key,
        meta=payload.meta,
    )
    session.commit()
    session.refresh(item)
    return item


@router.get("/memory/search", response_model=list[MemoryItemOut])
def search_memory(
    q: str = Query(..., min_length=1),
    namespace: str | None = None,
    limit: int = Query(5, ge=1, le=50),
    session: Session = Depends(get_session),
):
    return memory_store.search(session, q, namespace=namespace, limit=limit)
