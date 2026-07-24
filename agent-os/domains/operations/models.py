"""Typed IO models for the operations graph."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class OperationsInput(BaseModel):
    operation: str = Field(min_length=1, max_length=128)
    target: str = Field(min_length=1, max_length=256)
    payload: dict[str, Any] = Field(default_factory=dict)
    # Force approval even for lower-risk ops (defaults follow policy/tool metadata).
    require_approval: bool | None = None


class OperationsResult(BaseModel):
    operation: str
    target: str
    status: str  # succeeded | rejected | failed
    receipt_id: str | None = None
    approved: bool = False
    approver: str | None = None
    idempotent_replay: bool = False
    verification_passed: bool = False
    policy_reason: str = ""
