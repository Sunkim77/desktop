# AgentOS — Implementation Plan

A durable, extensible operating system for AI agents. The runtime kernel is
domain-agnostic; capabilities arrive as plug-in domain graphs.

## Guiding constraints observed for this environment

- **No Docker daemon** in the build environment → integration/e2e tests run
  against **SQLite (aiosqlite)** by default. PostgreSQL is the production
  source of truth and is fully supported via `DATABASE_URL`; `docker-compose.yml`
  provisions Postgres+pgvector, Redis, and the observability stack for real deployments.
- **No model API key** → the deterministic **mock provider** is the default
  everywhere (tests, local smoke). External providers (OpenAI, Ollama, vLLM)
  are config-gated adapters and never on the default path.
- The database driver is abstracted: `sqlite+aiosqlite` locally,
  `postgresql+asyncpg` in production. Postgres-only features (pgvector, JSONB
  operators) degrade to portable equivalents when running on SQLite, and that
  degradation is explicit in code and docs.

## Architecture layers

```
apps/            API, worker, CLI entrypoints (thin; no domain logic)
agent_os/        Runtime kernel + horizontal services (no domain logic/prompts)
  runtime/       Kernel: run lifecycle, state machine, checkpointing, retries, idempotency
  state/         Run/checkpoint schemas, state-schema versioning + migrations
  graphs/        Graph plug-in contract, registry, discovery, executor
  models/        Provider-neutral model router + provider adapters
  tools/         Typed tool protocol + governed registry + built-in tools
  policy/        Policy engine (in-process default-deny + OPA adapter interface)
  budgets/       Budget governor (pre-check + post-accounting)
  memory/        Working/conversation/episodic/semantic/procedural/artifact memory
  verification/  Verifier pipeline + bounded correction routing
  approvals/     Durable human approval requests
  artifacts/     Content-addressed artifact store (local FS + S3 interface)
  observability/ structlog, OTel tracing, Prometheus metrics, typed events, redaction
domains/         Plug-in domain graphs (research, operations)
persistence/     SQLAlchemy models, repositories, Alembic migrations
evals/           Evaluation harness exercising the real graph path
deployment/      Kubernetes manifests
```

## Phases

1. **Vertical slice** — config, DB, registry, mock provider, policy, budgets,
   events, checkpointing, minimal research graph, run API, unit tests, compose, smoke.
2. **Governed side effects** — typed tool registry, operations graph, durable
   approval pause/resume, idempotency, artifacts, integration + e2e tests.
3. **Memory & verification** — episodic/semantic/procedural memory, verifier
   pipeline, bounded correction loops, eval harness.
4. **Production foundations** — worker leases + recovery, OTel, metrics, OPA
   adapter, provider adapters, k8s, resilience tests, security hardening.

## Key design decisions (see docs/adr)

- ADR-0001: Modular monolith with API/worker/CLI entrypoints.
- ADR-0002: Internal deterministic graph executor with a LangGraph-compatible
  node contract (deterministic checkpointing + testability over framework lock-in).
- ADR-0003: SQLite default for tests, Postgres for production; dialect-aware persistence.
- ADR-0004: Provider-neutral model router; no domain graph touches a provider SDK.
- ADR-0005: Default-deny policy for irreversible/external side effects.
- ADR-0006: Explicit run-status state machine with rejected illegal transitions.

## Definition of done tracking

Tracked in README "Status" section; each DoD item maps to a test or script.
