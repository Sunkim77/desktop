"""Structured logging via structlog. Secrets are redacted by a processor."""

from __future__ import annotations

import logging
from typing import Any

import structlog

from agent_os.observability.redaction import redact

_configured = False


def _redact_processor(_logger: Any, _name: str, event_dict: Any) -> Any:
    return redact(event_dict)


def configure_logging(level: str = "INFO", json: bool = False) -> None:
    global _configured
    logging.basicConfig(level=getattr(logging, level.upper(), logging.INFO), format="%(message)s")
    renderer = (
        structlog.processors.JSONRenderer() if json else structlog.dev.ConsoleRenderer(colors=False)
    )
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            _redact_processor,
            structlog.processors.StackInfoRenderer(),
            renderer,
        ],
        wrapper_class=structlog.make_filtering_bound_logger(
            getattr(logging, level.upper(), logging.INFO)
        ),
        cache_logger_on_first_use=True,
    )
    _configured = True


def get_logger(name: str | None = None) -> structlog.stdlib.BoundLogger:
    if not _configured:
        configure_logging()
    return structlog.get_logger(name)
