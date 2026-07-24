"""Shared test fixtures. Every test runs on an isolated temp SQLite DB with the
deterministic mock provider — no Docker, no network, no API key.
"""

from __future__ import annotations

import os
import tempfile
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio

# Configure the environment BEFORE anything imports settings.
os.environ.setdefault("AGENT_OS_ENV", "test")
os.environ.setdefault("MODEL_DEFAULT_PROVIDER", "mock")
os.environ.setdefault(
    "AGENT_OS_DOMAINS",
    "domains.research.manifest:MANIFEST,domains.operations.manifest:MANIFEST",
)


@pytest_asyncio.fixture
async def db() -> AsyncIterator[str]:
    """Fresh temp SQLite DB + artifact dir per test."""
    from agent_os.config import reload_settings
    from persistence.database import create_all, dispose_engine

    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    art_dir = tempfile.mkdtemp(prefix="agentos_art_")
    os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{tmp.name}"
    os.environ["ARTIFACT_LOCAL_DIR"] = art_dir
    await dispose_engine()
    reload_settings()
    await create_all()
    try:
        yield tmp.name
    finally:
        await dispose_engine()
        import contextlib

        for path in (tmp.name,):
            with contextlib.suppress(OSError):
                os.unlink(path)


@pytest.fixture
def settings(db):
    from agent_os.config import get_settings

    return get_settings()


@pytest.fixture
def services(settings):
    from agent_os.runtime.services import RuntimeServices

    return RuntimeServices.build(settings)


@pytest.fixture
def kernel(services):
    from agent_os.runtime.kernel import Kernel

    return Kernel(services)


@pytest_asyncio.fixture
async def session(db):
    from persistence.database import session_scope

    async with session_scope() as s:
        yield s
