"""Test fixtures: isolated in-memory database and mock LLM per test."""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from company_os import db as db_module
from company_os.config import get_settings
from company_os.db import Base


def _memory_engine():
    """A shared in-memory SQLite engine (single connection via StaticPool)."""
    return create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )


@pytest.fixture(autouse=True)
def _mock_settings(monkeypatch):
    """Force deterministic mock mode and a fresh in-memory DB for each test."""
    get_settings.cache_clear()
    monkeypatch.setenv("MOCK_LLM", "true")
    monkeypatch.setenv("APPROVAL_THRESHOLD", "medium")
    monkeypatch.setenv("DATABASE_URL", "sqlite://")
    get_settings.cache_clear()

    # Also reset the cached LLM client so it picks up mock settings.
    from company_os.llm import adapter

    adapter.get_llm_client.cache_clear()
    yield
    get_settings.cache_clear()
    adapter.get_llm_client.cache_clear()


@pytest.fixture
def session():
    """A SQLAlchemy session backed by a shared in-memory SQLite database."""
    engine = _memory_engine()
    Base.metadata.create_all(bind=engine)
    TestSession = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, future=True)
    sess = TestSession()
    try:
        yield sess
    finally:
        sess.close()
        engine.dispose()


@pytest.fixture
def client(monkeypatch):
    """A FastAPI TestClient wired to an isolated in-memory database."""
    from fastapi.testclient import TestClient

    engine = _memory_engine()
    Base.metadata.create_all(bind=engine)
    TestSession = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, future=True)

    # Point the app's session factory and init at this engine.
    monkeypatch.setattr(db_module, "engine", engine)
    monkeypatch.setattr(db_module, "SessionLocal", TestSession)

    from company_os.main import create_app

    app = create_app()

    def _override_get_session():
        s = TestSession()
        try:
            yield s
        finally:
            s.close()

    from company_os.db import get_session

    app.dependency_overrides[get_session] = _override_get_session

    with TestClient(app) as c:
        yield c
    engine.dispose()
