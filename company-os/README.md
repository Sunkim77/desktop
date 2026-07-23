# Company OS

A runnable multi-agent business operating system inspired by the "Company OS" pattern:

- CEO/router agent
- Research, Marketing, Sales, Finance, Operations, Engineering, and Support specialist agents
- Legal/compliance reviewer agent
- Shared company memory
- Workflow orchestration
- Human approval gates
- Append-only audit log
- OpenAI-compatible model adapter for Kimi or another provider
- FastAPI API
- SQLite by default; easy PostgreSQL upgrade
- Deterministic mock mode for local development and tests

## Architecture

```text
User / API
    |
FastAPI Control Plane
    |
Workflow Engine
    +--> Planner / CEO Agent        (routes to a department, drafts a plan)
    +--> Specialist Agent           (produces the deliverable)
    +--> Reviewer Agent             (legal/compliance risk verdict)
    +--> Human Approval Gate        (pauses when risk >= threshold, or on escalation)
    +--> Finalizer                  (synthesizes the executive-ready result)
    |
Company Memory + Steps + Audit Events   (SQLite / PostgreSQL)
```

Each run moves through these states:

```text
pending -> planning -> executing -> reviewing
        -> awaiting_approval -> approved -> finalizing -> completed
                             \-> rejected
        (any stage) -> failed
```

Low-risk runs skip the human gate and complete automatically. Medium/high risk
runs (or any run the reviewer escalates) pause at `awaiting_approval` until a
human decision arrives.

## Quick start

```bash
cp .env.example .env
docker compose up --build
```

Open:

- API docs: http://localhost:8000/docs
- Health: http://localhost:8000/health

The container defaults to `MOCK_LLM=true`, so it runs fully offline with
deterministic responses out of the box.

Run a workflow:

```bash
curl -X POST http://localhost:8000/v1/runs \
  -H "Content-Type: application/json" \
  -d '{
    "objective": "Create a launch plan for a new AI consulting service",
    "department": "marketing",
    "risk_level": "medium"
  }'
```

Check a run (includes plan, steps, review, result, and audit events):

```bash
curl http://localhost:8000/v1/runs/<RUN_ID>
```

Approve a paused run:

```bash
curl -X POST http://localhost:8000/v1/runs/<RUN_ID>/approve \
  -H "Content-Type: application/json" \
  -d '{"approved": true, "comment": "Approved by founder"}'
```

## API summary

| Method | Path                        | Description                              |
| ------ | --------------------------- | ---------------------------------------- |
| POST   | `/v1/runs`                  | Create + run a workflow to the gate      |
| GET    | `/v1/runs`                  | List runs                                |
| GET    | `/v1/runs/{id}`             | Get a run with steps and audit events    |
| POST   | `/v1/runs/{id}/approve`     | Record a human decision and resume       |
| GET    | `/v1/runs/{id}/audit`       | Audit trail for a run                    |
| POST   | `/v1/memory`                | Add a shared memory item                 |
| GET    | `/v1/memory/search?q=`      | Keyword search over shared memory        |
| GET    | `/health`                   | Health/liveness                          |

## Command line

Run a workflow end-to-end without the HTTP server:

```bash
python -m company_os.cli "Launch a weekly newsletter" --department marketing --risk low
python -m company_os.cli "Sign a reseller agreement" --department sales --risk high --approve
```

## Kimi configuration

Set the values supplied by your Kimi account and disable mock mode:

```env
LLM_API_KEY=your_key
LLM_BASE_URL=https://api.moonshot.ai/v1
LLM_MODEL=your_available_kimi_model
MOCK_LLM=false
```

The adapter targets any OpenAI-compatible `/chat/completions` endpoint, so the
model name is configurable because account availability can vary.

## Local development

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
uvicorn company_os.main:app --reload
pytest
```

## Configuration reference

| Variable             | Default                        | Purpose                                   |
| -------------------- | ------------------------------ | ----------------------------------------- |
| `DATABASE_URL`       | `sqlite:///./company_os.db`    | SQLAlchemy URL (swap for PostgreSQL)      |
| `MOCK_LLM`           | `true`                         | Deterministic offline responses          |
| `LLM_API_KEY`        | —                              | Provider API key (when `MOCK_LLM=false`)  |
| `LLM_BASE_URL`       | `https://api.moonshot.ai/v1`   | OpenAI-compatible base URL                |
| `LLM_MODEL`          | `kimi`                         | Model name                                |
| `APPROVAL_THRESHOLD` | `medium`                       | Risk level at/above which a human gates   |

## Production upgrades

Before production use, add:

1. PostgreSQL and pgvector for durable semantic memory.
2. Redis/Celery, Temporal, or a queue for long-running jobs.
3. OAuth/OIDC authentication and tenant isolation.
4. Secret-manager integration.
5. Sandboxed tool execution.
6. OpenTelemetry traces and metrics.
7. Policy-as-code and per-tool authorization.
8. Retrieval ingestion for company documents.
9. Cost/token budgets and model routing.
10. Backup, retention, and incident-response policies.

## License

MIT — see [LICENSE](./LICENSE).
