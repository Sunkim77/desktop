<!--
  Document:  Agent Infrastructure Platform (AIP) — Documentation Index
  Version:   1.0.0
  Date:      2026-08-10
-->

# Agent Infrastructure Platform (AIP) — Documentation

Design and implementation specs for an **Agent Infrastructure Platform (AIP)** — the identity, memory, discovery, orchestration, and payment substrate that third-party agents build on ("the Agent Internet").

> These documents are a **technical design set**, independent of the host application. Every doc is versioned in its header comment and ships with a rendered PDF alongside the Markdown source.

## Documents

| Doc | Covers | Source | PDF |
|---|---|---|---|
| **Blueprint & Roadmap** | End-to-end architecture, security/trust/governance, developer & ecosystem strategy, 18-month phased roadmap, risk mitigation | [`ARCHITECTURE.md`](./ARCHITECTURE.md) | [`ARCHITECTURE.pdf`](./ARCHITECTURE.pdf) |
| **Identity & Orchestration** | `did:aip` method, VC-JWT/SD-JWT attestations, Biscuit capability tokens, OAuth-A handshake, offline verification; Orchestrator/Router/Saga gRPC interfaces, routing & fallback algorithms, replay contract | [`IDENTITY_AND_ORCHESTRATION_SPEC.md`](./IDENTITY_AND_ORCHESTRATION_SPEC.md) | [`IDENTITY_AND_ORCHESTRATION_SPEC.pdf`](./IDENTITY_AND_ORCHESTRATION_SPEC.pdf) |
| **Memory & Context** | Hybrid vector + knowledge-graph + KV storage, per-principal isolation, hybrid retrieval (RRF), reconciliation-on-write, GDPR erasure protocol with signed deletion receipts | [`MEMORY_AND_CONTEXT_SPEC.md`](./MEMORY_AND_CONTEXT_SPEC.md) | [`MEMORY_AND_CONTEXT_SPEC.pdf`](./MEMORY_AND_CONTEXT_SPEC.pdf) |
| **Payments & Transactions** | Money model & rails, spend-caveat enforcement, two-phase charge, escrow state machine, double-entry + Merkle settlement ledger, reversal & compliance | [`PAYMENTS_AND_TRANSACTIONS_SPEC.md`](./PAYMENTS_AND_TRANSACTIONS_SPEC.md) | [`PAYMENTS_AND_TRANSACTIONS_SPEC.pdf`](./PAYMENTS_AND_TRANSACTIONS_SPEC.pdf) |
| **Discovery & Tooling** | MCP conformance profile & signed manifest, side-effect classification, capability-graph registry (registration, semantic search, version pinning, federation), REST/GraphQL→MCP transpiler | [`DISCOVERY_AND_TOOLING_SPEC.md`](./DISCOVERY_AND_TOOLING_SPEC.md) | [`DISCOVERY_AND_TOOLING_SPEC.pdf`](./DISCOVERY_AND_TOOLING_SPEC.pdf) |

## The five core layers (from the blueprint)

```mermaid
flowchart LR
    ID[Identity & Auth] --> ORCH[Orchestration & Routing]
    DISC[Discovery & Tooling] --> ORCH
    MEM[Memory & Context] --> ORCH
    ORCH --> PAY[Payments & Transactions]
    ID -. spec .-> D2[Identity & Orchestration]
    ORCH -. spec .-> D2
    MEM -. spec .-> D3[Memory & Context]
    PAY -. spec .-> D4[Payments & Transactions]
```

### Spec coverage status

| Core layer | Depth | Where |
|---|---|---|
| Identity & Auth | Implementation spec | Identity & Orchestration |
| Orchestration & Routing | Implementation spec | Identity & Orchestration |
| Memory & Context | Implementation spec | Memory & Context |
| Payments & Transactions | Implementation spec | Payments & Transactions |
| Discovery & Tooling | Implementation spec | Discovery & Tooling |

> **All five core layers are now specced to implementation depth.**

## Cross-cutting invariants

These hold across every layer and are the reason the specs reference one another:

1. **Deterministic replay** — pinned replay keys + recorded external outputs; append-only, Merkle-chained ledgers.
2. **Least-privilege by default** — `$0` spend, deny-all egress, read-only until explicitly and cryptographically granted (Biscuit caveats).
3. **Per-principal isolation as a cryptographic boundary** — not a query filter.
4. **No anonymous facts / no unauthorized spend** — every memory carries provenance; every payment carries a spend caveat.

## Conventions

- **Normative** specs use RFC 2119 keywords (MUST / SHOULD / MAY).
- Wire formats (protobuf field names, token fields, HTTP headers) are the **contract**; changing one is a breaking change requiring a version bump in the doc header.
- Each doc's version and changelog live in the HTML comment at the top of the file.

## Regenerating the PDFs

PDFs are rendered from Markdown with live Mermaid diagrams via headless Chromium. See the repository session notes for the render pipeline (`marked` + `mermaid` + Playwright, print-to-PDF with A4 layout, GitHub-style callouts, and per-diagram error reporting).
