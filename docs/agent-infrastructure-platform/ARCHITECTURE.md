<!--
  Document:  Agent Infrastructure Platform (AIP) — Technical Blueprint & Execution Roadmap
  Status:    Draft
  Version:   1.0.0
  Date:      2026-08-10
  Owner:     Principal AI Systems Architect
  Changelog:
    1.0.0 (2026-08-10) — Initial blueprint: architecture, security, DX, 18-month roadmap, risk.
-->

# Agent Infrastructure Platform (AIP)
### A Technical Blueprint & 18-Month Execution Roadmap for the Agent Internet (Era 3)

| | |
|---|---|
| **Version** | 1.0.0 |
| **Status** | Draft |
| **Last updated** | 2026-08-10 |
| **Document owner** | Principal AI Systems Architect |

> [!IMPORTANT]
> **Core Design Thesis** — AIP is a *protocol and execution substrate*, not an application. We win by being the **lowest-trust, highest-determinism** layer that third-party agents can build on. Every design decision optimizes for four invariants, in priority order: **(1) Deterministic replay, (2) Least-privilege by default, (3) Sub-second capability routing, (4) Zero-config developer onboarding.** If a feature compromises invariant 1 or 2, it does not ship.

---

## 0. System Topology (10,000-ft View)

```mermaid
flowchart TB
    subgraph Edge["Agent Edge (3rd-party agents)"]
        A1[Consumer Agent]
        A2[Enterprise Agent]
        A3[Autonomous Worker]
    end

    subgraph Gateway["AIP Gateway (Zero-Trust Ingress)"]
        ID[Identity & Auth<br/>DID + OAuth-A]
        PDP[Policy Decision Point]
    end

    subgraph Control["Control Plane"]
        REG[Discovery Registry<br/>MCP + Capability Graph]
        ORCH[Orchestration &<br/>Routing Engine]
        MEM[Memory & Context<br/>Vector + KG]
    end

    subgraph Data["Data / Execution Plane"]
        SBX[Sandbox Executors<br/>gVisor / Firecracker]
        MCP[MCP Tool Servers]
        PAY[Payment Rails &<br/>Escrow Ledger]
    end

    subgraph Trust["Trust Fabric (cross-cutting)"]
        LOG[(Provenance Ledger<br/>Merkle-chained)]
        HITL[HITL Escalation Bus]
    end

    A1 & A2 & A3 --> ID --> PDP
    PDP --> REG & ORCH
    ORCH --> MEM
    ORCH --> SBX --> MCP
    ORCH --> PAY
    SBX -.emits.-> LOG
    PAY -.emits.-> LOG
    PDP -.escalate.-> HITL
    HITL -.approve/deny.-> PDP
```

**Plane separation is non-negotiable.** Control plane (routing, registry, policy) scales independently of the data plane (execution, MCP calls, payments). The Trust Fabric is a *write-only sink* that every plane emits to but none can mutate.

---

# 1. Architectural Core & Stack Layers

## 1.1 Identity & Auth

Agents need identity that is **portable, delegatable, revocable, and attestable to a human/org principal**. Human OAuth is insufficient because agents act *on behalf of* a chain of principals and must prove capability scope cryptographically.

### Protocol Stack

| Layer | Standard | Purpose |
|---|---|---|
| Root identity | **W3C DID** (`did:web`, `did:key`, `did:aip`) | Globally resolvable agent identifier decoupled from any single IdP |
| Credential format | **W3C Verifiable Credentials (VC-JWT / SD-JWT)** | Selective-disclosure attestations ("this agent is owned by org X, SOC2-verified") |
| Delegation | **OAuth 2.1 + "OAuth-A" extension** (RFC 9396 Rich Authorization Requests) | Scoped, time-boxed capability grants down a delegation chain |
| Session token | **Biscuit / Macaroons** (attenuable tokens) | Offline-verifiable, *caveat-attenuable* tokens — a parent agent can only *narrow* a child's scope, never widen |
| Machine attestation | **SPIFFE/SVID** for workload identity | Binds the DID to the actual running sandbox (prevents token replay from a different executor) |

> [!NOTE]
> **Why attenuable tokens (Biscuit) over plain JWTs:** In a multi-agent chain, Agent A delegates to Agent B delegates to Tool C. Biscuit lets each hop *append caveats* (`resource = invoices/*`, `expires < T+300s`, `max_spend < $5`) that are cryptographically bound and can only reduce authority. A JWT would require a round-trip to a central authz server at every hop — a latency and availability killer at network scale.

### Agent Identity Data Model

```jsonc
{
  "did": "did:aip:z6Mk...",
  "controller": "did:web:acme.com",          // human/org principal
  "delegation_chain": [                        // provenance of authority
    { "from": "did:web:acme.com", "granted": ["read:crm", "write:crm"], "exp": 1765000000 }
  ],
  "attestations": [                            // Verifiable Credentials
    { "type": "SOC2TypeII", "issuer": "did:aip:auditor-01", "proof": "..." }
  ],
  "capabilities_declared": ["mcp://crm.acme/*"],
  "reputation": { "score": 0.94, "executions": 128340, "dispute_rate": 0.0007 },
  "revocation_endpoint": "https://aip.dev/revoke/z6Mk...",  // StatusList2021
  "key_binding": { "spiffe_id": "spiffe://aip/exec/pool-3/wl-882", "alg": "EdDSA" }
}
```

### Programmatic Permissioning

- **Capability tokens, not role tokens.** Grants are expressed as `(action, resource, constraint)` triples, not roles. Constraints are enforced at the PDP (see §2.3).
- **Revocation:** StatusList2021 bitstring (revoke 130k+ credentials with one 16KB gzipped list) + push invalidation to the gateway's bloom-filter deny-cache (sub-100ms propagation).
- **Just-in-Time (JIT) scope elevation:** Default deny. An agent requesting `write:payments` triggers a policy path that may require HITL or step-up VC presentation.

---

## 1.2 Memory & Context

Memory is the highest-cost, highest-differentiation layer. We run a **hybrid store**: vectors for semantic recall, a knowledge graph for structured/relational truth, and a scoped KV/state layer for deterministic session continuity.

```mermaid
flowchart LR
    Q[Agent query] --> ROUTER{Memory Router}
    ROUTER -->|semantic| VEC[Vector Store<br/>HNSW/DiskANN]
    ROUTER -->|relational| KG[Knowledge Graph<br/>property graph]
    ROUTER -->|exact/state| KV[State Store<br/>versioned KV]
    VEC & KG & KV --> FUSE[Rank Fusion +<br/>Recency/Trust weighting]
    FUSE --> CTX[Assembled Context<br/>+ token budget guard]
```

### Component Specs

| Store | Technology class | Role | Consistency |
|---|---|---|---|
| Vector | HNSW (in-mem hot) → DiskANN (cold), quantized (PQ/SQ) | Semantic episodic recall | Eventual |
| Knowledge Graph | Property graph (labeled edges, temporal validity) | Entities, relationships, ground truth, dedup anchor | Strong (per-tenant) |
| State/KV | Versioned, MVCC KV (RocksDB/FoundationDB) | Session state, checkpoints, deterministic replay seeds | Strong, linearizable |

### Memory Model Principles

- **Tiered memory with TTL + salience decay.** Working (in-context) → Episodic (vector, decaying) → Semantic (KG, promoted on repeated access) → Archival (cold object store).
- **Write path is *reconciliation*, not append.** New facts are entity-resolved against the KG before storage; contradictions raise a `MEMORY_CONFLICT` event rather than silently accumulating (prevents the "poisoned memory" failure mode).
- **Cross-session retrieval = `(principal_did, agent_did, tenant, scope)` partition key.** Memory is *never* shared across principals without an explicit VC-backed grant. This is the primary GDPR/HIPAA isolation boundary.
- **Context assembly is deterministic and logged.** The exact retrieved chunk IDs + fusion weights are recorded in the provenance ledger so a replay reconstructs the identical context window.

> [!WARNING]
> **Memory is a compliance liability, not just a feature.** Every embedding is a copy of user data. Design the delete path *first*: a GDPR erasure must purge vector, KG node, KV history, *and* re-index — implemented as tombstone + async compaction with a cryptographic deletion receipt.

---

## 1.3 Discovery & Tooling

The registry is the **DNS of the Agent Internet.** Tools register capabilities; agents query by *intent*, not by URL.

### MCP Server Standard (AIP Profile)

We adopt **Model Context Protocol** as the base wire format and add a mandatory **AIP conformance profile**:

- **Manifest:** every MCP server publishes a signed `aip-manifest.json` (capabilities, JSON-Schema for each tool I/O, cost hints, latency SLO, side-effect class, required scopes).
- **Side-effect classification (mandatory):** every tool declares `read | write | payment | irreversible`. Routing and policy treat these classes differently (§2.3).
- **Semantic capability tags:** tools are embedded and indexed in a **Capability Graph** so routing can match `intent -> tool` semantically, with structured filters as guardrails.

### Tool Manifest Data Model

```jsonc
{
  "server_did": "did:aip:tool-crm-01",
  "tools": [{
    "name": "crm.create_contact",
    "input_schema": { "$ref": "#/schemas/CreateContact" },
    "output_schema": { "$ref": "#/schemas/Contact" },
    "side_effect": "write",
    "idempotency": "key-required",        // requires Idempotency-Key header
    "cost": { "unit": "call", "micros": 1200 },  // $0.0012
    "latency_slo_ms": { "p50": 180, "p99": 900 },
    "required_scopes": ["write:crm"],
    "reversible": true,
    "compensation": "crm.delete_contact"  // saga rollback handle
  }],
  "signature": "..."                       // signed by server_did key
}
```

### Legacy Translation Layer

REST/GraphQL/gRPC -> structured agent tools via an **OpenAPI/GraphQL-introspection -> MCP transpiler**. Auto-generates schemas, infers side-effect class (GET=read, POST/PUT/DELETE=write) with human override, and wraps in a rate-limited proxy. This is the **adoption flywheel** — day one, the entire existing web is agent-addressable.

---

## 1.4 Orchestration & Routing

The router turns an intent + budget into an executed plan across N tools/agents, optimizing a **cost x latency x reliability** objective.

```mermaid
sequenceDiagram
    participant A as Agent
    participant O as Orchestrator
    participant R as Registry
    participant P as PDP (policy)
    participant T as Tool/Sub-agent
    participant L as Ledger

    A->>O: intent + budget + deadline
    O->>R: capability match (semantic + schema filter)
    R-->>O: ranked candidates (cost, latency, trust)
    O->>P: authorize(candidate, scope, side_effect)
    P-->>O: permit / require_HITL / deny
    O->>T: invoke (idempotency-key, attenuated token)
    alt success
        T-->>O: result
    else failure / timeout
        O->>T: fallback candidate (circuit-break primary)
    end
    O-->>L: append execution span (Merkle)
    O-->>A: result + trace_id + cost_actual
```

### Routing Engine

| Concern | Mechanism |
|---|---|
| Capability matching | Vector match on intent -> tool embeddings, hard-filtered by JSON-Schema compatibility + required scopes |
| Cost/latency optimization | Weighted objective; solve as constrained shortest-path over the capability graph. Cache plans by `(intent_hash, tenant)` |
| Fallback logic | Circuit breakers per tool (half-open probes), N-tier fallback chains, hedged requests for p99-sensitive paths |
| Multi-agent coordination | **Saga pattern** for stateful workflows (compensating transactions for rollback); blackboard pattern for collaborative solving |
| Loop safety | Depth-limit + budget-decrement per hop + cycle detection on the delegation DAG (§5.1) |

> [!NOTE]
> **Determinism control:** every orchestration run pins `(model_version, temperature, seed, tool_manifest_versions, retrieved_context_ids)`. This tuple is the **replay key**. Non-determinism is confined to explicitly-declared boundaries (external tool outputs), which are recorded verbatim so replay is exact.

---

## 1.5 Payments & Transactions

Agents transacting autonomously require **programmable money with hard limits, escrow, and cryptographic settlement records.**

### Rails (layered, not religious)

| Rail | Use case | Settlement |
|---|---|---|
| Prepaid balance / credits | Intra-platform tool calls (micro) | Instant, off-ledger netting |
| Stablecoin / L2 (e.g. USDC on a rollup) | Cross-org, programmable escrow, micro-payments | Seconds, on-chain proof |
| Card networks (virtual cards w/ limits) | Legacy merchant purchases | Standard rails, JIT-issued scoped cards |
| ACH/wire | High-value settlement | Batch |

### Transaction Model

- **Every payment is authorized by an attenuated token** carrying a hard `max_spend` caveat. The PDP enforces cumulative spend against a per-agent, per-window budget.
- **Escrow via smart-contract or platform-held funds:** funds locked -> tool delivers -> cryptographic delivery proof -> release. Dispute window before release for `irreversible` class.
- **Idempotency-keyed & saga-wrapped:** payments always require an idempotency key; a failed downstream step triggers the declared compensation (refund/void).
- **Cryptographic execution ledger:** each transaction is a Merkle-chained entry `(from_did, to_did, amount, tool_call_hash, auth_token_hash, timestamp)` — publicly verifiable, tamper-evident.

```mermaid
sequenceDiagram
    participant A as Agent (buyer)
    participant E as Escrow Contract
    participant S as Tool/Seller
    participant L as Payment Ledger
    A->>E: lock(amount, condition=delivery_proof)
    A->>S: invoke(tool, idempotency_key)
    S-->>A: result + delivery_proof
    A->>E: submit(delivery_proof)
    E->>L: settle(release funds), append Merkle entry
    Note over E: dispute window for irreversible ops
```

> [!IMPORTANT]
> **Spend safety is a first-class security control, not a billing feature.** Default per-agent limits are $0. Every dollar of authority is explicitly granted, time-boxed, and revocable mid-flight. A compromised agent must be *financially inert* until scoped otherwise.

---

# 2. Security, Trust & Governance Engine

## 2.1 Zero-Trust Execution

- **No agent code runs unsandboxed.** Tool servers and agent-supplied code execute in **gVisor / Firecracker microVMs** (hardware-isolated, sub-150ms cold start with pooling).
- **Egress is default-deny.** Sandboxes get an explicit allow-list of destinations derived from the tool's declared scopes. No arbitrary outbound network.
- **Least-privilege scoping at three levels:** identity (what the agent *is* allowed), token (what *this session* narrows to), and runtime (what the *sandbox* can physically reach). Defense in depth — a policy bug in one layer is caught by another.
- **Ephemeral by default.** Sandboxes are single-use for `write`/`payment` class calls; no state persists between invocations except through the audited memory layer.

## 2.2 Auditability & Provenance

The **Provenance Ledger** is the platform's crown jewel — it makes agent behavior *legible and disputable*.

- **Every span is cryptographically chained.** Each execution step (identity assertion, policy decision, tool call, memory read, payment) emits a signed span into a Merkle-chained, append-only log (per-tenant Merkle tree, periodic anchoring to an external notary/chain for non-repudiation).
- **Deterministic replay:** given a `trace_id`, reconstruct the exact execution — same context, same seed, same tool-output records — for debugging, audit, and dispute resolution. External non-determinism is captured as recorded fixtures.
- **State inspection API:** point-in-time snapshot of any agent's memory, active grants, and spend at any span. This is what regulators and enterprise security teams will demand.

| Property | Guarantee | Mechanism |
|---|---|---|
| Tamper-evidence | Any mutation detectable | Merkle chaining + external anchoring |
| Non-repudiation | Actor cannot deny action | Ed25519 signatures per span |
| Reproducibility | Exact re-execution | Pinned replay key + recorded external outputs |
| Completeness | No silent gaps | Monotonic sequence numbers; gap = alarm |

## 2.3 Policy Enforcement

A central-logic, distributed-enforcement model: **Policy Decision Point (PDP)** compiles policy; **Policy Enforcement Points (PEP)** at the gateway and each executor enforce.

- **Policy engine:** OPA/Rego or Cedar. Policies are versioned, tested, and themselves logged to the provenance ledger.
- **Real-time guardrails:** input/output filtering (PII, prompt-injection detection, jailbreak classifiers), rate & spend limits, side-effect gating.
- **HITL escalation hooks:** any action matching a policy trip (`side_effect in {payment, irreversible}` above threshold, low agent reputation, novel tool) suspends execution and emits to the **HITL bus** (webhook/queue) with full context; execution resumes only on signed approval — which is itself logged.
- **Transaction reversal:** `write`/`payment` operations must declare a compensation handle. The saga coordinator can invoke rollback within the reversal window; `irreversible` ops *cannot* be auto-executed above threshold — they require HITL by construction.

```mermaid
flowchart TD
    ACT[Agent action request] --> CLASS{Side-effect class?}
    CLASS -->|read| ALLOW[Permit if scope ok]
    CLASS -->|write| CHK{Within budget<br/>& reputation ok?}
    CLASS -->|payment/irreversible| THRESH{Above threshold?}
    CHK -->|yes| ALLOW
    CHK -->|no| HITL
    THRESH -->|yes| HITL[HITL Escalation]
    THRESH -->|no| ALLOW
    HITL -->|approved| ALLOW
    HITL -->|denied| BLOCK[Deny + log]
    ALLOW --> LOG[(Provenance Ledger)]
    BLOCK --> LOG
```

---

# 3. Developer & Ecosystem Strategy

> [!IMPORTANT]
> **Developers adopt the platform with the shortest path from `curl` to a working, observable agent tool.** Every hour of onboarding friction halves adoption. The DX target: **`aip init` -> running local tool server with tracing in under 5 minutes.**

## 3.1 Developer Experience (DX)

| Surface | Deliverable |
|---|---|
| SDKs | TypeScript + Python first (cover ~90% of agent devs), then Go/Rust for high-perf tool servers. Typed, schema-generating, batteries-included auth. |
| CLI | `aip init / dev / deploy / logs / replay <trace_id> / simulate`. |
| Local simulation | Full local control-plane emulator (registry, PDP, mock ledger, mock payments) — deterministic, offline, no cloud dependency. |
| Observability | OpenTelemetry-native distributed tracing across agent hops, **token profiling** (per-hop token + $ cost), memory-retrieval inspector, and **replay debugging** (step through a production trace locally). |

**Debugging is the killer feature.** Multi-agent systems fail in ways stack traces don't capture. `aip replay <trace_id>` reconstructing a production failure locally, step-by-step with the exact context, is the differentiator that retains developers.

## 3.2 Interoperability

- **MCP-native**, contributing our conformance profile upstream to the open standard rather than forking — being the *reference implementation* is strategic leverage.
- **Legacy web translation** (§1.3) — REST/GraphQL/gRPC -> agent tools automatically.
- **Framework adapters:** first-class bindings for the major agent frameworks so AIP is a drop-in backend, not a rewrite.
- **Export/portability:** agent identity (DIDs), memory, and manifests are exportable in open formats. *No lock-in* is itself a trust signal that accelerates enterprise adoption.

## 3.3 Marketplace Strategy

| Element | Design |
|---|---|
| Tool registry | Public + private (enterprise) registries. Signed manifests, reputation scores, conformance badges (SOC2-verified, deterministic, HITL-safe). |
| Monetization | Per-call / subscription / outcome-based pricing declared in manifest; platform meters via the ledger. |
| Revenue share | Take-rate on tool call value (target ~10–20%), lower for high-volume/verified partners. Payments settle through §1.5 rails automatically. |
| Discovery ranking | Ranked by capability match x reputation x SLO adherence x price — *not* pay-to-rank, to preserve routing integrity. |
| Trust tiers | Unverified -> Community-verified -> Audited. Higher tiers unlock `payment`/`irreversible` side-effect classes and default-higher spend limits. |

---

# 4. Execution Roadmap (Phased)

> [!NOTE]
> **Sequencing logic:** Identity and observability first (nothing is safe or debuggable without them) -> memory and governance (enterprise readiness) -> payments and marketplace (network effects). We never ship payments before provenance, or orchestration before sandboxing.

## Phase 1 — Foundation (Months 0–6)

**Theme: Make agents *identifiable, tool-capable, and observable.***

| Milestone | Deliverable | Exit Criteria |
|---|---|---|
| Agent Identity v1 | `did:aip`, VC issuance, Biscuit tokens, revocation | External agent authenticates + delegates a scoped token, end-to-end |
| MCP Tool Servers | AIP conformance profile, signed manifests, legacy transpiler (REST->MCP) | 25+ reference tool servers live; any OpenAPI spec importable |
| Observability | OTel tracing, token/cost profiling, `aip replay` (basic) | Any tool call produces a replayable trace |
| DX Core | TS + Python SDKs, CLI, local simulator | `aip init` -> traced tool call in < 5 min |
| Provenance Ledger v1 | Merkle-chained span log (single-tenant) | Tamper-evident log verified by external audit |

**KPIs:** # registered tool servers, time-to-first-trace, weekly active developers.

## Phase 2 — Scale & Governance (Months 6–12)

**Theme: Make agents *stateful, coordinated, and enterprise-safe.***

| Milestone | Deliverable | Exit Criteria |
|---|---|---|
| Enterprise Memory | Hybrid vector+KG, tenant isolation, GDPR delete receipts | Cross-session recall with provable per-principal isolation |
| Orchestration Engine | Multi-agent saga coordination, fallback/circuit-breaking, cost/latency router | 5-hop workflow with automatic compensation on failure |
| Security/Sandboxing | gVisor/Firecracker executors, egress allow-listing, 3-layer least-privilege | Adversarial pentest: no sandbox escape, no scope escalation |
| Policy Engine | Cedar/OPA PDP, real-time guardrails, HITL escalation bus | Policy trip suspends + resumes on signed human approval |
| Compliance | SOC2 Type II in progress, HIPAA-eligible config, audit APIs | First enterprise design partner in production |

**KPIs:** p99 routing latency, orchestration success rate, HITL resolution time, isolation-violation count (target 0).

## Phase 3 — Network & Commerce (Months 12–18)

**Theme: Make agents *transact and form a marketplace.***

| Milestone | Deliverable | Exit Criteria |
|---|---|---|
| Agent Payment Rails | Prepaid + stablecoin/L2 escrow, scoped virtual cards, spend caveats | Agent completes autonomous purchase within hard spend limit + escrow |
| Cryptographic Ledger | Payment Merkle chain + external anchoring, dispute resolution | Independently verifiable settlement + working reversal path |
| Decentralized Registry | Federated/public tool registries, reputation, conformance tiers | Third-party registry federates without central gatekeeping |
| Capability Marketplace | Monetization, revenue share, ranked discovery | First $ of third-party developer revenue settled through platform |
| Network Effects | Cross-org agent-to-agent commerce | Agent A pays Agent B's tool, fully audited, across orgs |

**KPIs:** GMV through rails, marketplace tool count, third-party dev revenue, dispute rate.

```mermaid
gantt
    title AIP 18-Month Roadmap
    dateFormat  YYYY-MM
    axisFormat %b
    section Foundation
    Identity v1            :2026-01, 3M
    MCP Servers + Transpiler:2026-02, 4M
    Observability + DX     :2026-01, 5M
    Provenance Ledger v1   :2026-03, 3M
    section Scale & Governance
    Enterprise Memory      :2026-07, 4M
    Orchestration Engine   :2026-07, 5M
    Sandboxing + Policy    :2026-08, 4M
    SOC2 / Compliance      :2026-06, 6M
    section Network & Commerce
    Payment Rails + Escrow :2027-01, 4M
    Decentralized Registry :2027-02, 4M
    Marketplace            :2027-03, 4M
```

---

# 5. Risk Mitigation & Edge Cases

## 5.1 Hallucination & Cascading Failures in Multi-Agent Loops

| Failure mode | Mitigation |
|---|---|
| Runaway loops / infinite delegation | Hard **hop-depth limit** + **budget-decrement per hop** (each delegation spends from a finite budget) + **cycle detection** on the delegation DAG |
| Hallucinated tool calls | Every tool call validated against **JSON-Schema** at the PEP; malformed/nonexistent calls rejected before execution, not after |
| Error amplification | Circuit breakers isolate a failing tool; **saga compensation** rolls back partial state so one failure doesn't corrupt the workflow |
| Confidently-wrong outputs | Critical `write`/`payment` paths require **corroboration** (second-source verification or HITL); low-confidence outputs are flagged, not executed |
| Poisoned memory | Reconciliation-on-write raises `MEMORY_CONFLICT` on contradictions instead of silently accumulating false facts |

> [!WARNING]
> The dangerous failure is not one agent being wrong — it's *one wrong output becoming another agent's trusted input*. The budget-per-hop + schema-gate + provenance-tag on every fact is the structural defense: **no fact enters the system without a traceable, scope-checked origin.**

## 5.2 Latency & Inference Cost at Scale

- **Aggressive caching:** semantic cache on `(intent_hash, context_hash)`; plan cache on routing decisions; embedding cache. Cache hit = zero inference cost.
- **Model tiering / cascade:** cheap/fast models for routing & classification, frontier models only for hard reasoning steps. The router itself picks the cheapest model meeting the task's confidence bar.
- **Hedged + speculative execution** on p99-critical paths; batch non-urgent tool calls.
- **Token budgeting is enforced, not advisory** — every workflow carries a token/$ ceiling; overruns trip a guardrail, surfaced via the profiler so developers optimize with data.
- **Prompt compression + context pruning** — memory returns *minimal sufficient context*, not everything retrievable (deterministic, logged trimming).

## 5.3 Regulatory Compliance in Agentic Workflows

| Regime | AIP Control |
|---|---|
| **GDPR** | Per-principal memory partition; erasure path across vector+KG+KV with cryptographic **deletion receipts**; data-residency routing; provenance ledger = built-in Record of Processing Activities |
| **SOC2** | Provenance ledger + policy-as-code + sandbox isolation directly satisfy security/availability/confidentiality/processing-integrity criteria; audit APIs give continuous evidence |
| **HIPAA** | PHI tenants run in HIPAA-eligible executor pools; BAAs with sub-processors; PHI never embedded into shared vector space; egress allow-listing prevents exfiltration; full audit trail |
| **Cross-border / sovereignty** | Data-residency tags on memory partitions; routing engine respects jurisdiction constraints as hard policy filters |
| **Financial (payments)** | Spend caveats, escrow, reversal windows, KYC/KYB on high-tier marketplace sellers; the cryptographic ledger *is* the audit trail |

> [!IMPORTANT]
> **Compliance is emergent from the architecture, not bolted on.** Least-privilege scoping *is* GDPR data-minimization. The provenance ledger *is* the SOC2 audit trail and the GDPR processing record. Sandbox egress-control *is* HIPAA exfiltration prevention. We don't build compliance features — we build primitives that make compliance a query against the ledger.

---

## Closing: The Three Structural Bets

1. **Determinism as a product.** Replayable, provable execution is what turns "autonomous agents" from a liability into something an enterprise, an auditor, and a regulator can trust. It is our deepest moat.
2. **Least-privilege as the default posture.** $0 spend, deny-all egress, read-only until proven — safety that scales because it's structural, not policy-by-policy.
3. **Open protocol, reference implementation.** Own the standard (MCP+AIP profile) by being its best implementation and least lock-in-y host. The network effect accrues to the substrate everyone can build on without fear.
