"""Prometheus-compatible metrics. Uses a private registry so imports are safe
under test re-import. Metric failures never propagate to the workflow.
"""

from __future__ import annotations

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram, generate_latest

REGISTRY = CollectorRegistry()

runs_total = Counter(
    "agentos_runs_total", "Runs by terminal status", ["graph", "status"], registry=REGISTRY
)
nodes_total = Counter(
    "agentos_nodes_total", "Node executions", ["graph", "node", "outcome"], registry=REGISTRY
)
model_requests_total = Counter(
    "agentos_model_requests_total", "Model requests", ["provider", "outcome"], registry=REGISTRY
)
tool_calls_total = Counter(
    "agentos_tool_calls_total", "Tool calls", ["tool", "outcome"], registry=REGISTRY
)
model_tokens_total = Counter(
    "agentos_model_tokens_total", "Tokens consumed", ["provider"], registry=REGISTRY
)
run_cost_usd_total = Counter(
    "agentos_run_cost_usd_total", "Estimated cost in USD", ["graph"], registry=REGISTRY
)
active_runs = Gauge("agentos_active_runs", "Currently running runs", registry=REGISTRY)
node_duration_seconds = Histogram(
    "agentos_node_duration_seconds", "Node duration", ["graph", "node"], registry=REGISTRY
)


def render_latest() -> bytes:
    return generate_latest(REGISTRY)


CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"
