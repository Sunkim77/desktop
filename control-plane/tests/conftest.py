"""Shared fixtures: an in-memory control plane per test.

Each test gets an isolated SQLite database so nothing leaks between tests. A
short lease TTL keeps the lease-expiry test fast.
"""

from __future__ import annotations

import pytest

from control_plane.db import create_db_engine, init_db, make_session_factory
from control_plane.service import ControlPlane


def make_plane(lease_ttl_seconds: int = 30) -> ControlPlane:
    # A file-less shared-cache SQLite database, unique per engine instance.
    engine = create_db_engine("sqlite://")
    init_db(engine)
    return ControlPlane(
        make_session_factory(engine), engine, lease_ttl_seconds=lease_ttl_seconds
    )


@pytest.fixture
def plane() -> ControlPlane:
    return make_plane()


@pytest.fixture
def diamond_spec() -> dict:
    """topic fans out to a/b/c and converges on join (a diamond + fan)."""
    return {
        "name": "diamond",
        "attempt_budget": 16,
        "nodes": [
            {"key": "topic", "type": "seed", "input": {"q": "root"}},
            {
                "key": "a",
                "type": "work",
                "depends_on": ["topic"],
                "verifier": {"type": "non_empty"},
            },
            {
                "key": "b",
                "type": "work",
                "depends_on": ["topic"],
                "verifier": {"type": "non_empty"},
            },
            {
                "key": "c",
                "type": "work",
                "depends_on": ["topic"],
                "verifier": {"type": "non_empty"},
            },
            {
                "key": "join",
                "type": "synthesize",
                "depends_on": ["a", "b", "c"],
                "verifier": {"type": "non_empty"},
            },
        ],
    }
