# ADR-0001: Modular monolith with separate API/worker/CLI entrypoints

## Status
Accepted

## Context
The system needs API serving, background execution, and operator tooling. Full
microservices add operational cost before boundaries are proven.

## Decision
Ship a modular monolith: one Python package (`agent_os`) with strict internal
module boundaries, exposed through three thin entrypoints (`apps/api`,
`apps/worker`, `apps/cli`). Domains are plug-ins under `domains/`.

## Consequences
- Fast to develop and test; single deployable image, two run modes.
- Module boundaries (registry, router, repositories) are the seams that could
  later become services without rewriting callers.
