"""API request/response models. Typed, with OpenAPI examples."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class CreateRunBody(BaseModel):
    graph: str = Field(examples=["research"])
    graph_version: str | None = Field(default=None, examples=["1.0.0"])
    input: dict[str, Any] = Field(
        default_factory=dict,
        examples=[{"question": "How do durable checkpoints enable recovery?"}],
    )
    thread_id: str | None = None
    idempotency_key: str | None = Field(default=None, examples=["run-2026-0001"])
    mode: str = Field(default="inline", examples=["inline", "async"])
    deadline_seconds: float | None = None
    budget: dict[str, Any] | None = Field(
        default=None, examples=[{"max_model_calls": 50, "max_cost_usd": 1.0}]
    )

    model_config = {
        "json_schema_extra": {
            "examples": [
                {
                    "graph": "research",
                    "input": {"question": "How do durable checkpoints enable recovery?"},
                    "mode": "inline",
                },
                {
                    "graph": "operations",
                    "input": {"operation": "rotate_key", "target": "svc://payments"},
                    "mode": "inline",
                },
            ]
        }
    }


class RunView(BaseModel):
    id: str
    tenant_id: str
    graph: str
    graph_version: str
    status: str
    checkpoint_seq: int
    thread_id: str | None
    output: dict[str, Any] | None
    error: dict[str, Any] | None
    budget: dict[str, Any]
    created_at: str
    updated_at: str


class EventView(BaseModel):
    seq: int
    type: str
    node: str | None
    checkpoint_seq: int | None
    ts: str
    payload: dict[str, Any]


class GraphView(BaseModel):
    name: str
    version: str
    summary: str
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]
    tools: list[str]
    required_permissions: list[str]


class ApprovalView(BaseModel):
    id: str
    run_id: str
    status: str
    action_description: str
    tool_name: str | None
    risk_level: str
    policy_reason: str
    arguments: dict[str, Any]
    approver: str | None
    created_at: str
    expires_at: str | None


class ResolveApprovalBody(BaseModel):
    approver: str | None = Field(default=None, examples=["alice"])


class ArtifactView(BaseModel):
    id: str
    tenant_id: str
    run_id: str | None
    name: str
    mime_type: str
    content_hash: str
    size_bytes: int
    uri: str
    version: int
    provenance: dict[str, Any]
    created_at: str


class ErrorResponse(BaseModel):
    code: str
    error_class: str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)
