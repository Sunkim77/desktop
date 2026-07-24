"""Secret redaction. Applied before any persistence or telemetry emission."""

from __future__ import annotations

import re
from typing import Any

_SENSITIVE_KEY = re.compile(
    r"(api[_-]?key|secret|password|passwd|token|authorization|auth|bearer|"
    r"private[_-]?key|access[_-]?key|client[_-]?secret|credential)",
    re.IGNORECASE,
)

# Values that look like secrets even when the key is innocuous.
_SECRET_VALUE = re.compile(
    r"\b(sk-[A-Za-z0-9]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|Bearer\s+[A-Za-z0-9._-]{16,})"
)

REDACTED = "***REDACTED***"
_MAX_DEPTH = 20


def redact(value: Any, _depth: int = 0) -> Any:
    """Return a deep copy of ``value`` with secret-looking keys/values masked."""
    if _depth > _MAX_DEPTH:
        return REDACTED
    if isinstance(value, dict):
        out: dict[Any, Any] = {}
        for k, v in value.items():
            if isinstance(k, str) and _SENSITIVE_KEY.search(k):
                out[k] = REDACTED
            else:
                out[k] = redact(v, _depth + 1)
        return out
    if isinstance(value, (list, tuple)):
        return [redact(v, _depth + 1) for v in value]
    if isinstance(value, str):
        return _SECRET_VALUE.sub(REDACTED, value)
    return value


def redact_headers(headers: dict[str, str]) -> dict[str, str]:
    return {k: (REDACTED if _SENSITIVE_KEY.search(k) else v) for k, v in headers.items()}
