"""Database engine and session management.

SQLite is the zero-setup development default; PostgreSQL is the production
target. The only behavioural difference the rest of the code needs to know about
is whether ``SELECT ... FOR UPDATE SKIP LOCKED`` is available, which is exposed
via :func:`supports_skip_locked`.
"""

from __future__ import annotations

import os

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from .models import Base

DEFAULT_DATABASE_URL = "sqlite:///control-plane.db"


def database_url() -> str:
    return os.environ.get("DATABASE_URL", DEFAULT_DATABASE_URL)


def _is_memory_sqlite(url: str) -> bool:
    return url in ("sqlite://", "sqlite:///:memory:")


def create_db_engine(url: str | None = None) -> Engine:
    url = url or database_url()
    kwargs: dict = {"future": True}
    if url.startswith("sqlite"):
        # Allow the engine to be shared across FastAPI's threadpool workers.
        kwargs["connect_args"] = {"check_same_thread": False}
        if _is_memory_sqlite(url):
            # A single shared connection so every session sees the same in-memory
            # database; without this each pooled connection gets its own empty DB.
            kwargs["poolclass"] = StaticPool
    return create_engine(url, **kwargs)


def supports_skip_locked(engine: Engine) -> bool:
    """Row-level locking with SKIP LOCKED is a PostgreSQL feature.

    On SQLite the whole database is serialized by a single writer, so leasing is
    already race-free without explicit row locks.
    """
    return engine.dialect.name == "postgresql"


def init_db(engine: Engine) -> None:
    """Create tables if they do not exist.

    Production deployments should replace this with Alembic migrations; it exists
    so the development and test paths need no external tooling.
    """
    Base.metadata.create_all(engine)


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, expire_on_commit=False, future=True)
