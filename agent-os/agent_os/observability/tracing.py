"""OpenTelemetry tracing. No-op unless OTEL is enabled; export failures are
isolated so telemetry never breaks the workflow.
"""

from __future__ import annotations

import contextlib
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, ConsoleSpanExporter

from agent_os.observability.logging import get_logger

_log = get_logger("tracing")
_initialised = False


def configure_tracing(enabled: bool, endpoint: str | None, service_name: str = "agent-os") -> None:
    global _initialised
    if _initialised or not enabled:
        return
    provider = TracerProvider(resource=Resource.create({"service.name": service_name}))
    exporter: Any = ConsoleSpanExporter()
    if endpoint:
        try:
            from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter

            exporter = OTLPSpanExporter(endpoint=endpoint, insecure=True)
        except Exception as exc:
            _log.warning("otlp_exporter_unavailable", error=str(exc))
    provider.add_span_processor(BatchSpanProcessor(exporter))
    trace.set_tracer_provider(provider)
    _initialised = True


def get_tracer(name: str = "agent-os") -> trace.Tracer:
    return trace.get_tracer(name)


@contextmanager
def span(name: str, **attributes: Any) -> Iterator[Any]:
    tracer = get_tracer()
    with tracer.start_as_current_span(name) as sp:
        for k, v in attributes.items():
            if v is not None:
                with contextlib.suppress(Exception):
                    sp.set_attribute(k, v)
        yield sp
