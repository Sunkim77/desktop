# ADR-0005: Default-deny for irreversible and external side effects

## Status
Accepted

## Decision
The policy engine denies `irreversible_write` and `external_execution` tool
classes unless a rule explicitly permits them; permitted high-risk actions may
still require human approval. Read-only and reversible writes are allowed by
default within budget. Policy outputs carry reason code, explanation, and version.

## Consequences
Safe-by-default side-effect governance; every decision is persisted and auditable.
