"""Shared enums and constants for Company OS."""

from __future__ import annotations

from enum import Enum


class Department(str, Enum):
    """Business departments, each backed by a specialist agent."""

    RESEARCH = "research"
    MARKETING = "marketing"
    SALES = "sales"
    FINANCE = "finance"
    OPERATIONS = "operations"
    ENGINEERING = "engineering"
    SUPPORT = "support"


class RiskLevel(str, Enum):
    """Risk classification used by the approval gate."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"

    @property
    def rank(self) -> int:
        return {"low": 0, "medium": 1, "high": 2}[self.value]


class RunStatus(str, Enum):
    """Lifecycle of a workflow run."""

    PENDING = "pending"
    PLANNING = "planning"
    EXECUTING = "executing"
    REVIEWING = "reviewing"
    AWAITING_APPROVAL = "awaiting_approval"
    APPROVED = "approved"
    REJECTED = "rejected"
    FINALIZING = "finalizing"
    COMPLETED = "completed"
    FAILED = "failed"

    @property
    def is_terminal(self) -> bool:
        return self in {RunStatus.COMPLETED, RunStatus.REJECTED, RunStatus.FAILED}


class StepStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


# Roles that participate in a run beyond the department specialists.
ROLE_CEO = "ceo"
ROLE_REVIEWER = "legal-review"
ROLE_FINALIZER = "finalizer"
