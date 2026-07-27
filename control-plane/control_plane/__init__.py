"""Durable Agent Control Plane.

A runnable foundation that turns an agent graph into a durable execution system.
The control plane — not the prompt — owns dependencies, leases, retries, budgets,
verification, provenance, and terminal state.
"""

from __future__ import annotations

from .executors import DeterministicExecutor, Executor
from .service import (
    CompletionResult,
    ControlPlane,
    ControlPlaneError,
    LeasedNode,
    LeaseError,
    NotFoundError,
    RunView,
)
from .spec import GraphSpec, SpecError

__all__ = [
    "ControlPlane",
    "ControlPlaneError",
    "NotFoundError",
    "LeaseError",
    "RunView",
    "LeasedNode",
    "CompletionResult",
    "GraphSpec",
    "SpecError",
    "Executor",
    "DeterministicExecutor",
]

__version__ = "0.1.0"
