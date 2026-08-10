<!--
  Document:  AIP Implementation Spec — Discovery & Tooling
  Status:    Draft
  Version:   1.0.0
  Date:      2026-08-10
  Owner:     Principal AI Systems Architect
  Parent:    ./ARCHITECTURE.md (§1.3 Discovery & Tooling)
  Siblings:  ./IDENTITY_AND_ORCHESTRATION_SPEC.md, ./MEMORY_AND_CONTEXT_SPEC.md,
             ./PAYMENTS_AND_TRANSACTIONS_SPEC.md
  Changelog:
    1.0.0 (2026-08-10) — Initial deep-dive: MCP conformance profile & signed manifest,
                         capability-graph registry (registration, search, versioning,
                         federation), and the REST/GraphQL -> MCP transpiler.
-->

# AIP Implementation Spec — Discovery & Tooling

| | |
|---|---|
| **Version** | 1.0.0 |
| **Status** | Draft |
| **Last updated** | 2026-08-10 |
| **Parent doc** | [`ARCHITECTURE.md`](./ARCHITECTURE.md) §1.3 |
| **Siblings** | [Identity & Orchestration](./IDENTITY_AND_ORCHESTRATION_SPEC.md), [Memory](./MEMORY_AND_CONTEXT_SPEC.md), [Payments](./PAYMENTS_AND_TRANSACTIONS_SPEC.md) |
| **Scope** | MCP conformance profile, capability-graph registry, REST/GraphQL→MCP transpiler |

> [!IMPORTANT]
> This spec is **normative** (RFC 2119). The registry is the **DNS of the Agent Internet** — agents discover tools by *intent*, not URL. Three invariants govern it: **(1) every registered tool ships a signed manifest with a declared side-effect class — an unsigned or unclassified tool is not discoverable; (2) manifests are content-addressed and versioned so a pinned version reproduces a run exactly (feeds the Orchestrator replay key); (3) discovery ranking is capability × trust × SLO — never pay-to-rank, because the router trusts the ordering.**

---

## 0. Position in the Stack

```mermaid
flowchart LR
    DEV[Tool Developer] -- Register(signed manifest) --> REG[Registry /<br/>Capability Graph]
    LEGACY[REST / GraphQL API] -- introspect --> TRX[Transpiler] -- generated manifest --> REG
    ROUTER[Orchestrator Router] -- SearchCapabilities / Lookup --> REG
    ROUTER -- GetManifestVersion pin --> REG
    REG -. health + reputation .- MON[Health/Reputation]
    REG -. federate .- REG2[(Peer Registries)]
    PDP[PDP] -. scope check .- REG
```

The Registry is a **read-heavy control-plane service**. The Router (Identity/Orch spec §B.6) is its primary client; developers and the transpiler are the writers.

---

# Part A — MCP Conformance Profile (AIP Profile)

AIP uses **Model Context Protocol** as the base wire format and layers a mandatory **conformance profile** on top. A server that speaks MCP but fails the profile is a plain MCP server; only profile-conformant servers are AIP-discoverable.

## A.1 Profile requirements (what "AIP-conformant" means)

| # | Requirement | MUST/SHOULD |
|---|---|---|
| P-1 | Publish a signed `aip-manifest.json` at a well-known endpoint | MUST |
| P-2 | Declare a **side-effect class** per tool (`read`/`write`/`payment`/`irreversible`) | MUST |
| P-3 | Provide JSON-Schema for every tool's input **and** output | MUST |
| P-4 | Accept & honor `AIP-Idempotency-Key` for `write`/`payment` tools | MUST |
| P-5 | Verify inbound Biscuit tokens per Identity spec §A.5 | MUST |
| P-6 | Declare a compensation handle for reversible `write`/`payment` tools | SHOULD |
| P-7 | Emit OpenTelemetry spans with the inbound `AIP-Trace-Id` | SHOULD |
| P-8 | Publish cost + latency SLO hints per tool | SHOULD |

## A.2 The signed manifest (`aip-manifest.json`)

Extends the model in ARCHITECTURE §1.3. Served at `https://<host>/.well-known/aip-manifest.json`, signed by the server's DID key.

```jsonc
{
  "aip_manifest_version": "1.0",
  "server_did": "did:aip:1:z6MkTool-crm-01",
  "content_hash": "sha256:6b2f...c1",        // hash of the canonicalized body (see A.6)
  "published_at": "2026-08-10T00:00:00Z",
  "mcp": { "protocol_version": "2025-06-18", "transport": ["streamable-http"] },
  "conformance": { "profile": "aip/1.0", "tier": "audited", "badges": ["soc2","hitl-safe"] },
  "tools": [{
    "name": "crm.create_contact",
    "title": "Create CRM contact",
    "input_schema":  { "$ref": "#/schemas/CreateContact" },
    "output_schema": { "$ref": "#/schemas/Contact" },
    "side_effect": "write",                  // read | write | payment | irreversible
    "idempotency": "key-required",
    "reversible": true,
    "compensation": "crm.delete_contact",     // saga rollback handle
    "required_scopes": ["write:crm"],
    "cost": { "unit": "call", "micros": 1200 },
    "latency_slo_ms": { "p50": 180, "p99": 900 },
    "capability_tags": ["crm", "contact-management", "write"],
    "semantic_descriptor": "Create a new contact record in the CRM with name, email, and company."
  }],
  "schemas": { "CreateContact": { /* JSON-Schema */ }, "Contact": { /* JSON-Schema */ } },
  "signature": {
    "alg": "EdDSA", "kid": "did:aip:1:z6MkTool-crm-01#key-1",
    "value": "z3Jk...multibase"              // over content_hash
  }
}
```

## A.3 Side-effect classification (mandatory)

The single most load-bearing field. Routing, policy, and payments all branch on it.

| Class | Meaning | Routing / policy consequence |
|---|---|---|
| `read` | No state change | Freely routable; hedging & blind retry allowed |
| `write` | Reversible state change | Idempotency key required; compensation SHOULD exist; no hedging |
| `payment` | Moves money | Idempotency + spend caveat required; escrow-eligible; no hedging |
| `irreversible` | No compensation possible | HITL-gated above threshold; MUST be ordered last in a saga |

> [!WARNING]
> **Misdeclaring side-effect class is a conformance violation, not a hint.** A tool that performs a `write` but declares `read` bypasses idempotency and compensation guarantees. Audited-tier verification (A.5) includes behavioral probing to detect misdeclaration; a mismatch demotes the tool and flags it in the registry.

## A.4 Capability tags & semantic descriptors

Two discovery surfaces per tool:
- **`capability_tags`** — a controlled-vocabulary faceted filter (domain, action, data class). Exact-match, cheap, used as a hard pre-filter.
- **`semantic_descriptor`** — a natural-language sentence embedded into the Capability Graph (Part B) for intent → tool matching. The embedding, not the prose, is indexed.

## A.5 Conformance tiers & badges

| Tier | How earned | Unlocks |
|---|---|---|
| **unverified** | Self-registered, valid signature | `read` tools only; low default spend cap |
| **community-verified** | Signature + schema validation + N successful invocations + no dispute spikes | `write` tools; standard caps |
| **audited** | Third-party audit VC (Identity spec §A.2) + behavioral conformance probe | `payment`/`irreversible` tools; higher default caps; `soc2`/`hitl-safe` badges |

Tier is a **derived** registry attribute (like Memory's server-side authority) — a server **cannot** self-assert `audited`; it presents an audit VC and passes probing, and the registry computes the tier.

## A.6 Manifest signing & verification

```text
canonicalize(manifest_body_without_signature)  // JCS (RFC 8785) deterministic JSON
content_hash = sha256(canonical_bytes)
signature    = EdDSA(sign, server_did_key, content_hash)

verify(manifest) ->
  1. recompute content_hash over canonicalized body; MUST equal manifest.content_hash
  2. resolve manifest.server_did -> pubkey (Identity spec §A.1)
  3. EdDSA verify(signature.value, content_hash, pubkey)  // else reject: MANIFEST_SIG_INVALID
  4. every tool has input_schema AND output_schema AND side_effect  // else NON_CONFORMANT
  5. tier claim backed by a valid, unrevoked audit VC (if tier > community)  // else demote
```

## A.7 Capability negotiation (handshake)

On first contact the Router performs an MCP `initialize` and the server returns its profile capabilities; the Router caches the manifest by `content_hash` and only re-fetches on hash change (announced via the registry).

```mermaid
sequenceDiagram
    participant R as Router
    participant REG as Registry
    participant TS as Tool Server (MCP)
    R->>REG: Lookup(server_did)
    REG-->>R: manifest ref (content_hash, endpoint)
    R->>TS: MCP initialize (protocol_version, AIP profile)
    TS-->>R: capabilities + tools (matching manifest hash)
    R->>R: verify manifest signature + hash (A.6), cache by content_hash
```

---

# Part B — Capability-Graph Registry

The registry stores tools as nodes in a **capability graph**: tools, their semantic embeddings, typed relationships (alternatives, compositions, dependencies), and health/reputation signals. It is the index the Router queries.

## B.1 Data model (protobuf)

```protobuf
syntax = "proto3";
package aip.registry.v1;
import "google/protobuf/timestamp.proto";

message CapabilityNode {
  string tool_uri        = 1;   // mcp://<host>/<tool>  (stable identity)
  string server_did      = 2;
  string manifest_hash   = 3;   // content-addressed version (A.6)
  ToolProfile profile    = 4;   // side_effect, schemas ref, scopes, cost, SLO
  repeated float embedding= 5;  // semantic_descriptor embedding (indexed, ANN)
  repeated string tags   = 6;   // capability_tags (faceted filter)
  Tier tier              = 7;   // UNVERIFIED | COMMUNITY | AUDITED  (derived)
  Health health          = 8;   // live SLO adherence, breaker state
  Reputation reputation  = 9;
  RegState state         = 10;  // ACTIVE | DEPRECATED | SUSPENDED | REVOKED
}
enum Tier { UNVERIFIED = 0; COMMUNITY = 1; AUDITED = 2; }
enum RegState { ACTIVE = 0; DEPRECATED = 1; SUSPENDED = 2; REVOKED = 3; }

message ToolProfile {
  SideEffect side_effect = 1;   // READ | WRITE | PAYMENT | IRREVERSIBLE
  string input_schema_hash = 2;
  string output_schema_hash= 3;
  repeated string required_scopes = 4;
  uint64 cost_micros = 5;
  LatencySLO latency = 6;
  bool reversible = 7;
  string compensation = 8;
}
enum SideEffect { READ = 0; WRITE = 1; PAYMENT = 2; IRREVERSIBLE = 3; }
message LatencySLO { uint32 p50_ms = 1; uint32 p99_ms = 2; }

message Health { double slo_adherence = 1; string breaker_state = 2; google.protobuf.Timestamp last_probe = 3; }
message Reputation { double score = 1; uint64 invocations = 2; double dispute_rate = 3; }

// Typed edges between capabilities.
message CapabilityEdge {
  string from_tool = 1; string to_tool = 2;
  EdgeType type = 3;            // ALTERNATIVE | COMPOSES_WITH | DEPENDS_ON | SUPERSEDES
  double weight = 4;
}
enum EdgeType { ALTERNATIVE = 0; COMPOSES_WITH = 1; DEPENDS_ON = 2; SUPERSEDES = 3; }
```

## B.2 Registration protocol (gRPC)

```protobuf
service Registry {
  // Write path (developers + transpiler)
  rpc Register(RegisterRequest) returns (RegisterAck);       // validates + signs into graph
  rpc UpdateManifest(UpdateRequest) returns (RegisterAck);   // new content_hash = new version
  rpc Deprecate(DeprecateRequest) returns (Ack);             // ACTIVE -> DEPRECATED
  rpc Revoke(RevokeRequest) returns (Ack);                   // emergency pull

  // Read path (Router, agents) — mirrors the interface referenced in the Orchestration spec §B.6
  rpc Lookup(LookupRequest) returns (ManifestBundle);        // by server_did / tool_uri
  rpc SearchCapabilities(CapabilityQuery) returns (stream Candidate);
  rpc GetManifestVersion(VersionQuery) returns (ManifestVersion);  // pin for replay
}

message RegisterRequest { string signed_manifest = 1; }  // full aip-manifest.json
message RegisterAck { string server_did = 1; string manifest_hash = 2; RegStatus status = 3; repeated string errors = 4; }
enum RegStatus { ACCEPTED = 0; REJECTED = 1; ACCEPTED_WITH_WARNINGS = 2; }
```

**Registration algorithm:**

```text
Register(signed_manifest) ->
  1. verify(manifest)                      // A.6: hash + signature + conformance gates
       fail -> REJECTED(errors)
  2. resolve server_did; check not REVOKED; check controller owns the host (DID <-> domain)
  3. validate every JSON-Schema compiles; hash schemas -> input/output_schema_hash
  4. embed each semantic_descriptor (pinned model, temp=0) -> node.embedding
  5. compute tier (A.5): audit VC present & valid ? AUDITED-eligible : COMMUNITY/UNVERIFIED
  6. upsert CapabilityNode(manifest_hash = new version); PRIOR versions retained (immutable)
  7. infer edges: ANN neighbors -> ALTERNATIVE; shared schema I/O -> COMPOSES_WITH
  8. emit provenance span; return ACCEPTED(manifest_hash)
```

## B.3 Discovery / search API

`SearchCapabilities` is what the Router's `Match` (Identity/Orch spec §B.3.1) calls. Semantic recall, hard structured precision gates.

```protobuf
message CapabilityQuery {
  string intent = 1;                 // natural-language step intent
  repeated float intent_embedding = 2; // optional; server embeds if absent
  StructuredFilter filter = 3;
  uint32 k = 4;
}
message StructuredFilter {
  repeated string required_tags = 1;
  repeated string required_scopes = 2;
  SideEffect max_side_effect = 3;    // e.g. cap at WRITE — exclude payment/irreversible
  Tier min_tier = 4;
  uint32 latency_budget_ms = 5;
  bool exclude_open_breakers = 6;    // default true
}
```

```text
SearchCapabilities(q) ->
  1. e = q.intent_embedding ?? embed(q.intent)                 // deterministic
  2. ANN over node.embedding -> top-K*4 candidates             // recall
  3. HARD FILTER (precision — any failure drops the candidate):
       tags ⊇ required_tags
       required_scopes ⊆ caller granted scopes
       node.side_effect <= max_side_effect
       node.tier >= min_tier
       node.health.breaker_state != OPEN  (if exclude_open_breakers)
       node.state == ACTIVE
       latency.p99 <= latency_budget_ms
  4. RANK: capability_match x reputation x slo_adherence   (NOT price; see invariant)
  5. STREAM top-k Candidate{server_did, tool, side_effect, cost, latency, trust, match}
```

> [!IMPORTANT]
> **Discovery ranking excludes price on purpose.** The Router optimizes cost separately, with the agent's budget as a constraint. If the registry let sellers buy rank, the Router's trust in the ordering — and therefore every routing decision — would be compromised. Monetization (marketplace revenue share, ARCHITECTURE §3.3) happens at settlement, never at ranking.

## B.4 Version pinning for deterministic replay

Every tool version is content-addressed by `manifest_hash`. A run records the exact `manifest_hash` of each candidate it used (Identity/Orch spec §B.9 replay key). `GetManifestVersion(tool_uri, manifest_hash)` returns that immutable version even after the tool has since updated — so a replay resolves the *same* schema and cost the original run saw. Registrations are append-only; `UpdateManifest` mints a new hash and never mutates a prior one.

## B.5 Federation & decentralized registries

```mermaid
flowchart LR
    A[(Registry A<br/>public)] <-- signed gossip --> B[(Registry B<br/>enterprise)]
    A <-- signed gossip --> C[(Registry C<br/>regional)]
    R[Router] --> A
    A -. resolve foreign node .-> B
```

- Registries **federate** by exchanging signed CapabilityNode summaries; a node's authority is its signature + the server DID, so a Router can trust a foreign-registry entry without trusting the registry operator.
- **Private/enterprise registries** hold internal tools and may selectively publish to public peers. Resolution prefers the most local registry, falling back to federation.
- No central gatekeeper: a new registry joins by peering; conflicting entries for the same `tool_uri` are disambiguated by DID signature + reputation.

## B.6 Health & reputation

- **Active probing:** the registry periodically invokes a tool's declared health check (or a synthetic `read`), updating `slo_adherence` and the breaker state the Router reads.
- **Passive signals:** invocation outcomes, dispute rate (from the Payments ledger), and latency percentiles feed `Reputation.score`. Reputation is **derived server-side** from signed execution spans — a tool cannot self-report it.

---

# Part C — Legacy Translation Layer (REST/GraphQL → MCP)

The transpiler turns the existing web into agent tools automatically — the adoption flywheel (ARCHITECTURE §1.3). It ingests an OpenAPI or GraphQL schema and emits a conformant `aip-manifest.json` fronted by a proxy.

## C.1 Pipeline

```mermaid
flowchart LR
    SPEC[OpenAPI /<br/>GraphQL schema] --> PARSE[Parse + introspect]
    PARSE --> MAP[Map operations -> tools]
    MAP --> INFER[Infer side-effect class]
    INFER --> SCHEMA[Generate JSON-Schema I/O]
    SCHEMA --> AUTH[Map auth -> scopes]
    AUTH --> MANI[Emit signed manifest]
    MANI --> PROXY[Deploy rate-limited MCP proxy]
    PROXY --> REG[Register in graph]
```

## C.2 OpenAPI → MCP mapping

| OpenAPI element | MCP tool element |
|---|---|
| `operationId` | `tool.name` |
| `summary` / `description` | `semantic_descriptor` |
| path + query + body params | `input_schema` (merged JSON-Schema) |
| response schema (2xx) | `output_schema` |
| HTTP method | side-effect inference (C.4) |
| `tags` | `capability_tags` |
| `x-ratelimit` / inferred | proxy rate-limit config |
| `security` schemes | scope mapping (C.5) |

## C.3 GraphQL → MCP mapping

| GraphQL | MCP tool |
|---|---|
| `Query` field | tool, `side_effect = read` |
| `Mutation` field | tool, `side_effect = write` (or higher; C.4) |
| field args | `input_schema` |
| return type (introspected) | `output_schema` |
| `@deprecated` | manifest `DEPRECATED` on that tool |

Each root field becomes one tool; nested selection sets are exposed as a `fields` input parameter so the agent controls the projection.

## C.4 Side-effect inference (with mandatory human confirmation for money)

```text
infer_side_effect(op) ->
  REST:  GET/HEAD/OPTIONS            -> read
         PUT/PATCH/DELETE            -> write
         POST                        -> write, UNLESS path/description matches
                                        payment lexicon (charge|pay|order|refund|transfer)
                                        -> flag as PAYMENT_CANDIDATE (needs confirmation)
  GraphQL: Query -> read; Mutation -> write (same payment-lexicon escalation)

  // Safety default: when uncertain, choose the MORE restrictive class.
  PAYMENT_CANDIDATE and any 'irreversible' guess are NEVER auto-published;
  they require explicit human confirmation before the manifest ships.
```

> [!WARNING]
> **The transpiler fails safe toward *more* restriction.** A `POST` that might move money is escalated to a `payment`/`irreversible` candidate and **blocked from auto-publish** until a human confirms the class. Mis-inferring a payment as a `write` would strip escrow and HITL protection — so the ambiguous case is gated, never guessed in the permissive direction.

## C.5 Auth & credential mapping

| Legacy auth | AIP mapping |
|---|---|
| API key / bearer | Stored in the proxy's secret vault; the agent presents a Biscuit scope, the proxy injects the upstream credential (agent never sees it) |
| OAuth2 client-credentials | Proxy holds the client secret; mints upstream tokens per call |
| mTLS | Proxy terminates AIP mTLS, originates upstream mTLS |

The proxy is the **credential boundary**: agents authorize with AIP scopes; upstream secrets never leave the proxy. Scope names are derived from OpenAPI `security` requirements (e.g. `write:orders`).

## C.6 Rate-limit & safety proxy

The generated MCP proxy enforces: per-agent rate limits, upstream circuit breaking, request/response schema validation (rejecting malformed calls before they hit the legacy API), PII redaction on responses per data class, and idempotency-key pass-through for `write`/`payment` tools.

## C.7 Generated manifest (excerpt)

```jsonc
{
  "server_did": "did:aip:1:z6MkProxy-stripe-01",
  "conformance": { "profile": "aip/1.0", "tier": "community" },
  "provenance": { "generated_from": "openapi:3.1", "source": "https://api.stripe.com/openapi.json",
                  "transpiler_version": "1.0.0", "human_confirmed_payment_tools": ["charges.create"] },
  "tools": [{
    "name": "charges.create", "side_effect": "payment",   // escalated + human-confirmed
    "idempotency": "key-required", "required_scopes": ["payment:charges"],
    "input_schema": { "$ref": "#/schemas/CreateCharge" },
    "output_schema": { "$ref": "#/schemas/Charge" }
  }]
}
```

---

# Part D — Security, Errors & SLOs

## D.1 Trust & security

- **Signed everything:** manifests, federation gossip, and reputation inputs are signed; the registry stores no unattributed data.
- **DID ↔ host binding:** a server registering `mcp://crm.acme/...` MUST prove control of the host (well-known DID document at the domain), preventing tool-name squatting.
- **Poisoning defense:** discovery only returns signed, conformant nodes; tier and reputation are derived, not asserted (consistent with Memory §C.2 and Payments compliance).

## D.2 Error taxonomy

| AIP code | gRPC status | Meaning | Caller action |
|---|---|---|---|
| `AIP-REG-400-NONCONFORMANT` | `INVALID_ARGUMENT` (3) | Missing schema/side-effect/etc. | Fix manifest, re-register |
| `AIP-REG-401-MANIFEST-SIG` | `UNAUTHENTICATED` (16) | Signature/hash mismatch | Re-sign over canonical body |
| `AIP-REG-403-HOST-BINDING` | `PERMISSION_DENIED` (7) | DID doesn't control the host | Prove domain control |
| `AIP-REG-404-NOVERSION` | `NOT_FOUND` (5) | Pinned `manifest_hash` unknown | Use current version or fail replay |
| `AIP-REG-409-TIER` | `FAILED_PRECONDITION` (9) | Tier too low for declared side-effect | Complete audit/verification |
| `AIP-REG-422-PAYMENT-UNCONFIRMED` | `FAILED_PRECONDITION` (9) | Transpiled payment tool not human-confirmed | Confirm classification |
| `AIP-REG-503-FEDERATION` | `UNAVAILABLE` (14) | Peer registry unreachable | Serve local; retry federation |

## D.3 Service-level objectives

| Path | Target | Notes |
|---|---|---|
| `SearchCapabilities` (warm) | p99 < 40 ms | ANN + structured filter |
| `Lookup` by DID (cached) | p99 < 10 ms | content-hash cache |
| `GetManifestVersion` (pin) | p99 < 15 ms | immutable version fetch |
| `Register` (validate+sign+embed) | p99 < 300 ms | schema compile + embedding |
| Health-probe freshness | ≤ 60 s | breaker state the Router reads |
| Federation propagation | ≤ 5 min | signed gossip convergence |

---

## Appendix — End-to-end: register → discover → invoke

```mermaid
sequenceDiagram
    participant DEV as Tool Dev
    participant REG as Registry
    participant AG as Agent
    participant R as Router
    participant TS as Tool Server
    DEV->>REG: Register(signed aip-manifest.json)
    REG->>REG: verify sig+hash, compile schemas, embed, compute tier
    REG-->>DEV: ACCEPTED(manifest_hash)
    AG->>R: intent (needs "create a CRM contact")
    R->>REG: SearchCapabilities(intent, filter{max_side_effect: WRITE})
    REG-->>R: ranked Candidate[] (by match x trust x SLO)
    R->>REG: GetManifestVersion(tool_uri, hash)  // pin for replay
    R->>TS: MCP initialize + invoke (Biscuit, idempotency-key)
    TS-->>R: result (schema-valid)
    R-->>AG: result + trace (records manifest_hash)
```
