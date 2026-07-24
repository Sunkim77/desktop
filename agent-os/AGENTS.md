# AGENTS.md — AgentOS repository instructions

This subtree (`agent-os/`) is a self-contained Python project (the host repo is
GitHub Desktop, unrelated). All commands below run from `agent-os/`.

## Toolchain

- Python 3.12+, managed with `uv`.
- `uv sync` installs deps; `uv run <cmd>` runs inside the venv.

## Everyday commands

```bash
make install     # uv sync
make format       # ruff format
make lint         # ruff check
make typecheck    # mypy
make test         # full pytest suite (SQLite, mock provider — no Docker/keys needed)
make smoke        # end-to-end smoke script against the real runtime
make eval         # evaluation harness → evals/results/latest.json
make up / down    # docker compose (needs a Docker daemon)
make migrate      # alembic upgrade head
```

## Non-negotiable rules for changes here

1. **The runtime kernel (`agent_os/`) contains no domain prompts or business
   logic.** Domain behavior lives in `domains/`.
2. **No domain graph instantiates a provider SDK.** All model calls go through
   `agent_os.models.router.ModelRouter`.
3. **The default model provider is the deterministic mock.** The suite must pass
   with no network and no API key. Never move an external provider onto the
   default path.
4. **Default-deny** for `irreversible_write` / `external_execution` tools unless
   policy explicitly permits.
5. **Never store hidden chain-of-thought.** Persist inspectable operational
   records only; redact secrets before persistence/telemetry.
6. **UTC-aware datetimes and UUIDs everywhere.** Use `agent_os.observability.clock`.
7. Add/adjust tests for every contract change. Do not weaken tests to hide
   failures; fix the root cause.
8. Keep the repo runnable at the end of every change.

## Adding things (see README for full guides)

- New domain graph → add a package under `domains/` exporting a `MANIFEST`
  (`agent_os.graphs.contract.DomainManifest`) discovered via entry point or the
  `AGENT_OS_DOMAINS` env list. No kernel edits.
- New model provider → implement `agent_os.models.base.ModelProvider`, register
  in the router, gate behind config.
- New tool → implement `agent_os.tools.base.Tool`, register in the tool registry
  with full metadata (risk, side-effect class, permissions, approval).
