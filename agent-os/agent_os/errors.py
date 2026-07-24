"""Error taxonomy. Every failure classifies into one of these categories so the
runtime kernel can decide retry vs. approval vs. terminal handling.
"""

from __future__ import annotations

from enum import Enum


class ErrorClass(str, Enum):
    RETRYABLE = "retryable"
    APPROVAL_REQUIRED = "approval_required"
    POLICY_DENIED = "policy_denied"
    BUDGET_EXHAUSTED = "budget_exhausted"
    CANCELLED = "cancelled"
    TERMINAL = "terminal"


class AgentOSError(Exception):
    """Base error. Carries a stable machine-readable code and a class."""

    code: str = "agentos_error"
    error_class: ErrorClass = ErrorClass.TERMINAL

    def __init__(self, message: str, *, code: str | None = None, details: dict | None = None):
        super().__init__(message)
        self.message = message
        if code:
            self.code = code
        self.details = details or {}

    def to_dict(self) -> dict:
        return {
            "code": self.code,
            "class": self.error_class.value,
            "message": self.message,
            "details": self.details,
        }


class RetryableError(AgentOSError):
    code = "retryable_error"
    error_class = ErrorClass.RETRYABLE


class ModelTimeoutError(RetryableError):
    code = "model_timeout"


class ToolExecutionError(AgentOSError):
    code = "tool_execution_failed"
    error_class = ErrorClass.TERMINAL


class PolicyDeniedError(AgentOSError):
    code = "policy_denied"
    error_class = ErrorClass.POLICY_DENIED


class ApprovalRequiredError(AgentOSError):
    code = "approval_required"
    error_class = ErrorClass.APPROVAL_REQUIRED


class BudgetExhaustedError(AgentOSError):
    code = "budget_exhausted"
    error_class = ErrorClass.BUDGET_EXHAUSTED


class CancelledError(AgentOSError):
    code = "cancelled"
    error_class = ErrorClass.CANCELLED


class IllegalStateTransition(AgentOSError):
    code = "illegal_state_transition"
    error_class = ErrorClass.TERMINAL


class ValidationError(AgentOSError):
    code = "validation_error"
    error_class = ErrorClass.TERMINAL


class NotFoundError(AgentOSError):
    code = "not_found"
    error_class = ErrorClass.TERMINAL


class ConcurrencyConflict(RetryableError):
    code = "concurrency_conflict"


class GraphNotFoundError(NotFoundError):
    code = "graph_not_found"


class ProviderUnavailableError(RetryableError):
    code = "provider_unavailable"
