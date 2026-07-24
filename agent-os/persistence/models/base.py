"""Declarative base and portable column types (dialect-aware)."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from agent_os.observability.clock import utcnow
from sqlalchemy import DateTime, String, TypeDecorator
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.types import JSON


class Base(DeclarativeBase):
    pass


class PortableJSON(TypeDecorator):
    """JSONB on PostgreSQL, JSON on SQLite/others. Same Python interface."""

    impl = JSON
    cache_ok = True

    def load_dialect_impl(self, dialect: Any) -> Any:
        if dialect.name == "postgresql":
            return dialect.type_descriptor(JSONB())
        return dialect.type_descriptor(JSON())


class TZDateTime(TypeDecorator):
    """Timezone-aware datetime. Stores UTC; returns tz-aware datetimes even on
    SQLite (which otherwise drops tzinfo)."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Any) -> datetime | None:
        return value

    def process_result_value(self, value: datetime | None, dialect: Any) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            from datetime import UTC

            return value.replace(tzinfo=UTC)
        return value


def utc_column() -> Any:
    from sqlalchemy.orm import mapped_column

    return mapped_column(TZDateTime, default=utcnow)


IdStr = String(36)
