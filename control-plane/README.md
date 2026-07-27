# Durable Agent Control Plane

A runnable foundation for turning an agent graph into a durable execution
system. The control plane, not the prompt, owns dependencies, leases, retries,
budgets, verification, provenance, and terminal state.

> This project lives in the `control-plane/` directory of the repository and is
> entirely self-contained. Run every command below from inside this directory.

## What is implemented

- Typed DAG specification with missing-edge and cycle validation
- SQLAlchemy-backed runs, nodes, dependencies, attempts, artifacts, and events
- SQLite zero-setup development mode; PostgreSQL for production
- Dependency-aware fan-out and convergence
- Atomic worker leases with expiration and `SKIP LOCKED` on PostgreSQL
- Per-node retries and run-level attempt budgets
- Deterministic verification gates
- Append-only event/provenance history
- Replaceable executor protocol and a zero-credential deterministic executor
- FastAPI endpoints and a local worker
- Tests for fan-out, convergence, cycle rejection, verification, and retries

## Architecture

```mermaid
flowchart TD
    API["FastAPI control plane"] --> DB["PostgreSQL / SQLite state"]
    DB --> S["Dependency scheduler"]
    S --> L["Worker leases"]
    L --> E["Executor adapters"]
    E --> V["Verification gates"]
    V -->|pass| A["Artifacts and events"]
    V -->|retry| S
```

Workers are stateless. They lease a ready node, execute it, and submit output.
Only the control plane is allowed to change workflow state.

### Module map

| Module | Responsibility |
| --- | --- |
| `spec.py` | Typed DAG spec; missing-edge, self-edge, duplicate, and cycle validation |
| `models.py` | SQLAlchemy tables: runs, nodes, dependencies, attempts, artifacts, events |
| `db.py` | Engine/session creation; SQLite vs. PostgreSQL capability detection |
| `scheduler.py` | Pure readiness and terminal-state computation |
| `verification.py` | Deterministic verification gate registry |
| `executors.py` | `Executor` protocol + zero-credential `DeterministicExecutor` |
| `service.py` | `ControlPlane`: the only owner of state transitions |
| `worker.py` | Stateless local worker loop |
| `api.py` | FastAPI HTTP surface |
| `cli.py` | `control-plane` command |

## Run locally

```bash
cd control-plane
python -m venv .venv
source .venv/bin/activate
pip install -e '.[dev]'
pytest
uvicorn control_plane.api:app --reload
```

The default database is `control-plane.db` (SQLite). For PostgreSQL:

```bash
cp .env.example .env
docker compose up --build
```

Create a run:

```bash
curl -s http://localhost:8000/v1/runs \
  -H 'content-type: application/json' \
  --data @examples/research_graph.json
```

Lease ready work (note the `x-worker-id` header):

```bash
curl -s http://localhost:8000/v1/runs/RUN_ID/lease \
  -H 'content-type: application/json' \
  -H 'x-worker-id: worker-1' \
  --data '{"limit": 16}'
```

Complete a leased node:

```bash
curl -s http://localhost:8000/v1/runs/RUN_ID/nodes/market/complete \
  -H 'content-type: application/json' \
  -H 'x-worker-id: worker-1' \
  --data '{"output":{"value":"market findings"},"evidence":{"source":"worker"}}'
```

Inspect provenance:

```bash
curl -s http://localhost:8000/v1/runs/RUN_ID/events
```

Or let the deterministic local worker finish the run end to end:

```bash
control-plane create examples/research_graph.json   # prints a run id
control-plane run RUN_ID
```

## HTTP API

| Method | Path | Purpose |
| --- | --- | --- |
| `POST` | `/v1/runs` | Create and validate a run from a graph spec |
| `GET` | `/v1/runs/{run_id}` | Run and per-node status |
| `GET` | `/v1/runs/{run_id}/events` | Append-only provenance history |
| `POST` | `/v1/runs/{run_id}/lease` | Lease ready work (`x-worker-id` header) |
| `POST` | `/v1/runs/{run_id}/nodes/{node_key}/complete` | Submit output for verification |
| `POST` | `/v1/runs/{run_id}/nodes/{node_key}/fail` | Report an executor-side failure |

## Adding an LLM executor

Implement the `Executor` protocol in `executors.py`. Keep credentials and model
selection outside workflow definitions. The adapter receives only:

1. The node's typed input.
2. Verified outputs from its declared upstream dependencies.

It returns a JSON-compatible result. The control plane then runs the configured
verification gate and owns retry or transition decisions.

Production adapters should add:

- Idempotency keys using `run_id + node_key + attempt`
- Model, prompt, tool, and token provenance
- Hard timeouts and cancellation
- Sandbox or Git-worktree allocation for editing nodes
- Artifact upload before completion acknowledgement
- Test-command verifiers running outside the implementing agent

## Semantics worth knowing

- **Readiness.** A node becomes `ready` only when every declared upstream has
  `succeeded`. Nodes with no upstreams start `ready`; all others start `blocked`.
- **Leases.** A lease claims a `ready` node (or reclaims one whose lease has
  expired) for a single worker for `LEASE_TTL_SECONDS`. Only the lease holder may
  complete or fail the node.
- **Retries and budget.** A verification or execution failure reschedules the
  node while `retries_used <= max_retries` *and* the run-level `attempt_budget`
  has room. Each granted retry consumes one budget unit, so the budget caps total
  retries run-wide even when individual nodes would allow more.
- **Terminal state.** Any failed node fails the run; all nodes succeeded succeeds
  the run. Both are computed by the plane, never asserted by a worker.

## Production hardening roadmap

1. Replace `create_all()` with Alembic migrations.
2. Move event delivery to an outbox plus Kafka/NATS.
3. Add tenant identity, RBAC, secrets, and policy enforcement.
4. Add heartbeats and lease renewal for long tasks.
5. Store large outputs in object storage; keep digests and URIs in PostgreSQL.
6. Add OpenTelemetry traces, queue-depth metrics, cost accounting, and SLOs.
7. Add worktree/sandbox allocation and deterministic merge queues.
8. Add human approval nodes for irreversible or ambiguous actions.
