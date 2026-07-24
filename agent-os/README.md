# AgentOS

A durable, extensible **operating system for AI agents**. AgentOS turns several
independent agent architectures into one reusable runtime: a domain-agnostic
**kernel** plus **plug-in domain graphs**, with durable state, checkpoint
recovery, model-provider routing, a governed tool registry, layered memory,
policy enforcement, cost/execution budgets, verification loops, human approval
gates, event-based observability, and artifact management.

The initial system ships with two plug-in graphs — **research** and
**operations** — proving the extension contracts without special-casing them in
the kernel.

> **Runs offline by default.** The default database is SQLite and the default
> model provider is a **deterministic mock**, so the full test suite, smoke
> test, and eval harness pass with **no Docker and no API key**. PostgreSQL
> (+pgvector) is the production source of truth; OpenAI/Ollama/vLLM are opt-in
> adapters. See ADR-0003 and ADR-0004.

---

## Architecture

```
apps/            API, worker, CLI entrypoints (thin; no domain logic)
agent_os/        Runtime kernel + horizontal services (no domain prompts/logic)
  runtime/       Kernel: lifecycle, checkpointing, retries, idempotency, queue
  state/         Run/checkpoint schemas + state-schema versioning & migrations
  graphs/        Plug-in contract, registry (entry-point discovery), executor
  models/        Provider-neutral router + mock/OpenAI/Ollama/vLLM adapters
  tools/         Typed tool protocol + governed runner + built-in tools
  policy/        Default-deny engine (+ OPA adapter)
  budgets/       Budget governor (pre-check + post-accounting)
  memory/        working/conversation/episodic/semantic/procedural/artifact
  verification/  Verifier pipeline + bounded correction routing
  approvals/     Durable human approval requests
  artifacts/     Content-addressed store (local FS + S3 interface)
  observability/ structlog, OTel traces, Prometheus metrics, typed events, redaction
domains/         Plug-in domain graphs (research, operations)
persistence/     SQLAlchemy models, repositories, Alembic migrations
evals/           Evaluation harness (exercises the real graph path)
deployment/      Kubernetes manifests + OTel/Prometheus configs
```

Diagrams (component, run lifecycle, plug-in lifecycle, approval pause/resume,
tool execution, model routing, deployment) are in
[`docs/diagrams.md`](docs/diagrams.md). Design decisions are in
[`docs/adr/`](docs/adr/); the build plan is in
[`docs/implementation-plan.md`](docs/implementation-plan.md).

### Durability guarantee

A node's tool executions, its emitted events, and the checkpoint that advances
the graph cursor all commit in **one transaction**. If a node crashes after a
side effect but before its checkpoint, the whole transaction rolls back — the
side effect is not half-applied — and the failure is recorded in a separate
transaction. Combined with tool **idempotency keys**, this makes at-least-once
job delivery safe. (Proven by `tests/resilience/test_crash_after_side_effect_rolls_back`.)

---

## Setup

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/).

```bash
cd agent-os
make install          # uv sync --extra dev
cp .env.example .env   # optional; defaults work offline
```

## Local run (no Docker, no keys)

```bash
make smoke            # end-to-end against the real runtime (SQLite + mock provider)
make test             # full test suite
make eval             # evaluation harness → evals/results/latest.json

# Run a graph from the CLI
uv run python -m apps.cli.main graphs
uv run python -m apps.cli.main run research --input '{"question":"How do durable checkpoints enable recovery?"}'

# Start the API (SQLite auto-creates its schema on startup)
uv run python -m apps.api.main       # http://localhost:8000/docs
```

## Docker run

Requires a Docker daemon. Brings up Postgres+pgvector, Redis, API, worker, and
the observability stack (OTel Collector, Prometheus, Grafana).

```bash
make up               # docker compose up -d --build  (runs migrations first)
curl localhost:8000/health
curl localhost:8000/ready
make down
```

## Migrations

PostgreSQL is migrated with Alembic; SQLite auto-creates its schema for local/tests.

```bash
make migrate                       # uv run alembic upgrade head
uv run alembic revision -m "msg"    # new migration
```

## API examples

```bash
# Create + run a research graph (inline mode returns the completed run)
curl -sX POST localhost:8000/v1/runs -H 'content-type: application/json' -d '{
  "graph": "research",
  "input": {"question": "How do durable checkpoints enable recovery?"}
}' | jq '.status, .output.executive_summary'

# Operations run pauses for approval
RUN=$(curl -sX POST localhost:8000/v1/runs -H 'content-type: application/json' -d '{
  "graph":"operations","input":{"operation":"rotate_key","target":"svc://payments"}}')
echo "$RUN" | jq '.status'                       # waiting_for_approval
AID=$(curl -s localhost:8000/v1/approvals | jq -r '.[0].id')
curl -sX POST localhost:8000/v1/approvals/$AID/approve -d '{"approver":"alice"}'

# Inspect the operational event history (replay)
curl -s localhost:8000/v1/runs/$(echo "$RUN" | jq -r .id)/events | jq '.[].type'
```

Full request/response schemas and examples are in the OpenAPI docs at `/docs`.
Errors return a stable machine-readable shape:
`{"code","error_class","message","details"}`.

---

## Extending AgentOS

### Add a domain graph (no kernel changes)

1. Create `domains/<name>/` with `models.py` (Pydantic input/output),
   `nodes.py` (async `(ctx, state) -> NodeResult` functions), and `manifest.py`
   exporting `MANIFEST = DomainManifest(...)`.
2. Register it for discovery — add an entry point under
   `[project.entry-points."agent_os.domains"]` in `pyproject.toml`, or list its
   dotted path in `AGENT_OS_DOMAINS`.
3. Declare `policy_config`, `tools`, and `eval_cases` on the manifest. The
   registry enforces runtime/state/checkpoint version compatibility.

Nodes never touch a provider SDK or execute a tool directly — they call
`ctx.call_model(...)` and `ctx.call_tool(...)`, which enforce budget, policy,
permissions, approval, idempotency, and emit events.

### Add a model provider

Implement `agent_os.models.base.ModelProvider`, register it in
`build_default_router`, and gate it behind config. The router selects providers
by capability, availability, allowlist, latency, cost, remaining budget, data
sensitivity, tenant config, and fallback order. Domains never see the provider.

### Add a tool

Implement `agent_os.tools.base.Tool` with full `ToolMeta` (side-effect class,
risk, permissions, timeout, retry policy, idempotency, approval) and register it
in `build_default_registry`. `irreversible_write` / `external_execution` are
**default-deny** — grant them explicitly in a domain's `policy_config`.

### Policy configuration

The in-process engine is default. Rules merge from each domain's
`policy_config`. For OPA, point `OPAPolicyEngine` at your server; a reference
policy mirroring the defaults is in `policies/agentos.rego`.

### Approval flow

High-risk operations pause durably (`waiting_for_approval`) with a persisted
approval request. Resolve via `POST /v1/approvals/{id}/approve|reject`; the
kernel resumes from the checkpoint. Side effects already executed are not
repeated (idempotency).

### Observability

Structured logs (structlog, secrets redacted), OTel traces (enable with
`OTEL_ENABLED`), Prometheus metrics at `/metrics`, and typed events persisted per
run. Replay a run's history: `uv run python -m apps.cli.main events <run_id>` or
`GET /v1/runs/{id}/events`. Observability failures never corrupt the workflow
(the DB event sink runs in a savepoint; the emitter swallows sink errors).

---

## Testing

```bash
make test-unit         # status machine, registry, router, policy, budgets, redaction, migrations, ...
make test-integration  # checkpoints, optimistic concurrency, events, memory isolation, queue leases
make test-contract     # common contracts vs each provider/tool/graph/artifact adapter/policy engine
make test-resilience   # timeouts, tool failure, crash-atomicity, lease expiry, dup delivery, migration, telemetry-fail
make test-e2e          # research completes; ops pause/resume; dup no-dup; budget; restart-resume
make eval              # evaluation harness (real graph path)
```

All suites run on SQLite with the mock provider — no Docker, no keys. External
adapters (OpenAI/Ollama/vLLM, OPA) are exercised through mocked transports.

---

## Delivery semantics (worker & queue)

- **At-least-once** job delivery. Jobs are **leased** (not deleted) while running;
  leases expire so abandoned work is recovered. Run execution is idempotent
  (checkpoint cursor + tool idempotency keys), so re-delivery is safe.
- Backends: `memory` (single-process/dev) and `postgres`/`sqlite` durable queue
  (`queue_jobs` table with lease columns). Redis is used for cross-process
  coordination in production; the DB queue is the default durable backend so the
  system runs without Redis locally.
- The worker drains in-flight jobs on `SIGTERM`/`SIGINT` (graceful shutdown).

---

## Security notes

- Development identity (`DevIdentityProvider`, header-based) is a placeholder for
  OIDC — **not for production**. Roles map to permissions in `agent_os.security`.
- Repository interfaces are **tenant-scoped**; cross-tenant reads return
  not-found. Secrets are redacted before persistence/telemetry.
- Input size is bounded (`MAX_INPUT_BYTES`); CORS is configurable; no secrets in
  source control (`.env.example` only).
- **No sandboxing is claimed.** The `simulated_operation` tool is a stand-in for
  real external execution; a real subprocess/container tool must be a distinct
  high-risk tool behind explicit policy and approval.

See `SECURITY.md`-style items in the **Deployment review** section of the final
report and ADR-0005.

---

## Status vs. Definition of Done

| Item | Status |
| --- | --- |
| `uv sync` succeeds | ✅ |
| Migrations apply to a clean DB | ✅ `alembic upgrade head` |
| API and worker start | ✅ |
| `/health` & `/ready` behave correctly | ✅ |
| Both domain graphs registered | ✅ research + operations |
| Research run completes through the real runtime | ✅ |
| Operations run pauses & resumes after approval | ✅ |
| Checkpoints survive application restart | ✅ (e2e + smoke) |
| Duplicate delivery does not duplicate side effect | ✅ |
| Budgets enforced | ✅ |
| Policy decisions persisted | ✅ |
| Verification results persisted | ✅ |
| Event history queryable | ✅ API/CLI |
| Artifacts stored outside graph state | ✅ content-addressed |
| Unit / integration / contract / resilience / e2e tests pass | ✅ 83 tests |
| Lint (ruff) & types (mypy) pass | ✅ |
| Smoke script succeeds | ✅ |
| Eval harness | ✅ 9/9 cases |

## Current limitations

- Integration/e2e tests run on **SQLite**, not Postgres, because the build
  environment has no Docker daemon. The persistence layer is dialect-aware and
  the compose stack provisions real Postgres+pgvector for production. Postgres
  specifics (pgvector ANN, `FOR UPDATE SKIP LOCKED`) degrade to portable
  equivalents on SQLite (in-Python cosine similarity; optimistic claim on the
  queue) and are marked in code.
- External provider adapters (OpenAI/Ollama/vLLM), the S3 artifact adapter, and
  the OPA engine are **config-gated** and tested via mocked transport — not
  exercised against live infrastructure.
- Graphs run on an internal deterministic executor with a LangGraph-compatible
  node contract (ADR-0002); LangGraph itself is a declared, documented
  integration path rather than the execution engine today.
- OTel tracing is wired but only smoke-verified via the console/OTLP exporter.

## License

MIT.
