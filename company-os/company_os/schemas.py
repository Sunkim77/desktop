"""Pydantic request/response models for the API."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from .constants import Department, RiskLevel


class RunCreate(BaseModel):
    objective: str = Field(..., min_length=3, description="The business objective to achieve.")
    department: Department = Field(
        default=Department.OPERATIONS,
        description="Requested department; the CEO may re-route.",
    )
    risk_level: RiskLevel = Field(
        default=RiskLevel.MEDIUM, description="Risk classification for the approval gate."
    )


class ApprovalDecision(BaseModel):
    approved: bool
    comment: str | None = None
    decided_by: str | None = None


class StepOut(BaseModel):
    id: str
    index: int
    role: str
    title: str
    status: str
    input: str | None = None
    output: str | None = None
    created_at: datetime

    class Config:
        from_attributes = True


class AuditEventOut(BaseModel):
    id: str
    kind: str
    message: str
    data: dict | None = None
    created_at: datetime

    class Config:
        from_attributes = True


class RunOut(BaseModel):
    id: str
    objective: str
    department: str
    risk_level: str
    status: str
    plan: dict | None = None
    review: dict | None = None
    result: str | None = None
    error: str | None = None
    created_at: datetime
    updated_at: datetime
    steps: list[StepOut] = []

    class Config:
        from_attributes = True


class RunDetail(RunOut):
    events: list[AuditEventOut] = []


class MemoryItemOut(BaseModel):
    id: str
    namespace: str
    key: str | None = None
    content: str
    created_at: datetime

    class Config:
        from_attributes = True


class MemoryCreate(BaseModel):
    content: str = Field(..., min_length=1)
    namespace: str = "global"
    key: str | None = None
    meta: dict | None = None
