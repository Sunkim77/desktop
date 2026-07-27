"""Assemble a ready-to-use control plane from configuration.

Centralises engine creation, schema initialisation, and wiring so both the API
process and the CLI construct an identical plane.
"""

from __future__ import annotations

import os

from .db import create_db_engine, init_db, make_session_factory
from .service import ControlPlane

DEFAULT_LEASE_TTL_SECONDS = 30


def build_control_plane(
    database_url: str | None = None,
    lease_ttl_seconds: int | None = None,
) -> ControlPlane:
    engine = create_db_engine(database_url)
    init_db(engine)
    session_factory = make_session_factory(engine)
    ttl = lease_ttl_seconds
    if ttl is None:
        ttl = int(os.environ.get("LEASE_TTL_SECONDS", DEFAULT_LEASE_TTL_SECONDS))
    return ControlPlane(session_factory, engine, lease_ttl_seconds=ttl)
