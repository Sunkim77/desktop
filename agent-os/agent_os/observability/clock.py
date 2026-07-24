"""Time and identifier primitives. Always UTC-aware; always collision-safe ids."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime


def utcnow() -> datetime:
    """Return a timezone-aware UTC timestamp."""
    return datetime.now(UTC)


def new_id() -> str:
    """Return a collision-safe identifier (UUID4 hex string)."""
    return uuid.uuid4().hex


def new_uuid() -> uuid.UUID:
    return uuid.uuid4()
