# ADR-0003: SQLite for tests/local, PostgreSQL as production source of truth

## Status
Accepted

## Context
PostgreSQL (+pgvector) is the production source of truth. The build/test
environment has no Docker daemon, so the suite must run without it.

## Decision
Persistence is dialect-aware. Default `DATABASE_URL` is `sqlite+aiosqlite`;
production uses `postgresql+asyncpg`. Postgres-specific features (pgvector,
JSONB operators) have portable fallbacks (Python-side cosine similarity, JSON
text columns) selected at runtime by dialect. Alembic migrations target Postgres;
SQLite schema is created via `metadata.create_all` for tests.

## Consequences
- Full suite runs offline. Production keeps Postgres as authoritative store.
- Semantic memory uses pgvector in prod, deterministic in-Python similarity on SQLite.
