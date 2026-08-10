<!--
  Document:  AIP Implementation Spec — Identity Protocol & Orchestration Engine
  Status:    Draft
  Version:   1.0.0
  Date:      2026-08-10
  Owner:     Principal AI Systems Architect
  Parent:    ./ARCHITECTURE.md (§1.1 Identity & Auth, §1.4 Orchestration & Routing)
  Changelog:
    1.0.0 (2026-08-10) — Initial deep-dive: did:aip method, token wire formats,
                         OAuth-A handshake, verification algorithm; Orchestration
                         gRPC service interfaces, routing/fallback/saga algorithms.
-->

# AIP Implementation Spec — Identity Protocol & Orchestration Engine

| | |
|---|---|
| **Version** | 1.0.0 |
| **Status** | Draft |
| **Last updated** | 2026-08-10 |
| **Parent doc** | [`ARCHITECTURE.md`](./ARCHITECTURE.md) §1.1, §1.4 |
| **Scope** | Concrete wire formats, algorithms, and service interfaces for two core layers |

> [!IMPORTANT]
> This spec is **normative**. Keywords **MUST / SHOULD / MAY** are RFC 2119. Anything under "Non-normative" is illustrative. Every token in this document is a *complete, verifiable example* — not a sketch. Field names are the on-wire contract; changing one is a breaking protocol change and requires a version bump.

---

# Part A — Identity & Auth Protocol

## A.0 Actors & Trust Roles

| Role | DID prefix | Responsibility |
|---|---|---|
| **Principal** | `did:web:*` | Human/org root of authority; controls agents |
| **Agent** | `did:aip:*` | Autonomous actor; holds delegated capability |
| **Tool Server** | `did:aip:*` | MCP endpoint; verifies inbound capability tokens |
| **Issuer / Auditor** | `did:aip:*` | Signs Verifiable Credentials (attestations) |
| **Authorization Server (AS)** | `did:web:aip.dev` | Mints session/capability tokens (OAuth-A) |
| **Gateway (PEP)** | — | Verifies tokens at ingress; enforces PDP decisions |

```mermaid
flowchart LR
    P[Principal<br/>did:web] -- controls --> AG[Agent<br/>did:aip]
    ISS[Issuer/Auditor] -- signs VC --> AG
    AG -- token request --> AS[Auth Server]
    AS -- Biscuit --> AG
    AG -- Biscuit + attenuate --> AG2[Sub-agent]
    AG2 -- Biscuit --> TS[Tool Server]
    TS -- verify offline --> TS
```

---

## A.1 The `did:aip` DID Method

### A.1.1 Syntax

```
did:aip:<network>:<method-specific-id>
              │            │
              │            └── multibase(base58btc, Ed25519 pubkey) OR registry handle
              └── "1" (mainnet) | "test"
```

- `did:aip:1:z6MkpTHR8VNsBxYAAWHut2Geadd9jSwuBV8xRoAnwWsdvktH` — **key-derived** (self-certifying; the id *is* the public key).
- `did:aip:1:acme-billing-agent` — **registry handle** (human-readable; resolves via the AIP registry to a DID document). Handles **MUST** be claimed by a controlling `did:web`.

### A.1.2 DID Document (resolution result)

`GET https://resolver.aip.dev/1.0/identifiers/did:aip:1:z6Mk...` →

```jsonc
{
  "@context": ["https://www.w3.org/ns/did/v1", "https://w3id.org/security/suites/ed25519-2020/v1"],
  "id": "did:aip:1:z6MkpTHR8VNsBxYAAWHut2Geadd9jSwuBV8xRoAnwWsdvktH",
  "controller": "did:web:acme.com",
  "verificationMethod": [{
    "id": "#key-1",
    "type": "Ed25519VerificationKey2020",
    "controller": "did:aip:1:z6MkpTHR8VNsBxYAAWHut2Geadd9jSwuBV8xRoAnwWsdvktH",
    "publicKeyMultibase": "z6MkpTHR8VNsBxYAAWHut2Geadd9jSwuBV8xRoAnwWsdvktH"
  }],
  "authentication": ["#key-1"],
  "assertionMethod": ["#key-1"],
  "capabilityDelegation": ["#key-1"],       // MUST be present to delegate
  "capabilityInvocation": ["#key-1"],       // MUST be present to call tools
  "service": [
    { "id": "#aip-manifest", "type": "AIPCapabilityManifest",
      "serviceEndpoint": "https://acme.com/.well-known/aip-manifest.json" },
    { "id": "#revocation", "type": "StatusList2021",
      "serviceEndpoint": "https://aip.dev/status/acme#4200" }
  ],
  "aipMetadata": {
    "created": "2026-03-01T00:00:00Z",
    "reputationEndpoint": "https://aip.dev/rep/z6Mk...",
    "keyRotationPolicy": "P90D"
  }
}
```

> [!NOTE]
> **Self-certifying by default.** For `did:aip:1:z6Mk…` the id encodes the Ed25519 public key, so a verifier resolves the DID document *offline* by decoding the multibase — no network call, no trusted resolver. Registry handles trade that for human-readability and require one cached resolver lookup (TTL-bounded, signed).

### A.1.3 Method Operations

| Op | Mechanism | Auth |
|---|---|---|
| Create | Publish DID doc to registry (handle) or none (key DID) | Signed by controller `did:web` |
| Read | Multibase decode (key) or resolver GET (handle) | — |
| Update | Signed `did-update` op; monotonically increasing `version` | `capabilityDelegation` key |
| Deactivate | StatusList revoke + `deactivated: true` | Controller key |
| Rotate | New key added, old moved to `nextKeyRotation`, overlap window `P7D` | Controller key |

---

## A.2 Verifiable Credentials (Attestations)

Attestations ("this agent is SOC2-audited", "owned by Acme") are **W3C VCs** serialized as **VC-JWT** (compact) with **SD-JWT** selective disclosure for privacy-sensitive claims.

### A.2.1 VC-JWT (compact form)

Header + payload (base64url segments shown decoded):

```jsonc
// --- JOSE header ---
{ "alg": "EdDSA", "typ": "vc+jwt", "kid": "did:aip:1:z6MkAuditor01#key-1" }
// --- payload ---
{
  "iss": "did:aip:1:z6MkAuditor01",                 // issuer (auditor)
  "sub": "did:aip:1:z6MkpTHR8...",                  // the agent being attested
  "nbf": 1772323200, "exp": 1793923200,             // 12-month validity
  "jti": "urn:uuid:9f1c...-vc-soc2",
  "vc": {
    "@context": ["https://www.w3.org/ns/credentials/v2"],
    "type": ["VerifiableCredential", "SOC2TypeIICredential"],
    "credentialStatus": {
      "id": "https://aip.dev/status/auditor#77",
      "type": "StatusList2021Entry", "statusPurpose": "revocation",
      "statusListIndex": "77", "statusListCredential": "https://aip.dev/status/auditor"
    },
    "credentialSubject": {
      "id": "did:aip:1:z6MkpTHR8...",
      "soc2": { "type": "II", "auditWindow": "2025-06..2026-05", "scope": ["security","availability"] }
    }
  }
}
// signature = EdDSA over base64url(header) "." base64url(payload)
```

### A.2.2 SD-JWT (selective disclosure)

For claims an agent wants to *prove selectively* (e.g. reveal `owner_org` but not `contract_id`), the issuer emits an SD-JWT. Digests replace values in the payload; the holder releases only the disclosures it chooses.

```
<Issuer-signed JWT>~<Disclosure: owner_org>~<Disclosure: kyc_tier>~
```

```jsonc
// SD-JWT payload (issuer-signed) — values replaced by salted digests
{
  "iss": "did:aip:1:z6MkAuditor01", "sub": "did:aip:1:z6MkpTHR8...",
  "_sd_alg": "sha-256",
  "_sd": [ "0x8f3a...owner", "0x1c22...kyc", "0x77ab...contract" ],
  "exp": 1793923200
}
// Disclosure (base64url of a JSON triple [salt, key, value]) — presented à la carte:
//   ["s4lt_a1", "owner_org", "did:web:acme.com"]     -> digest 0x8f3a...owner
//   ["s4lt_b2", "kyc_tier", "verified"]              -> digest 0x1c22...kyc
```

> [!TIP]
> **Rule of thumb:** VC-JWT for coarse, public attestations (audit badges). SD-JWT when the *presence* of a claim is sensitive (KYC tier, contract linkage). Never put PII in a plain VC-JWT — it is bearer-readable at every hop.

---

## A.3 Capability / Session Tokens — **Biscuit**

The working credential an agent carries to call tools is a **Biscuit** (offline-verifiable, attenuable). Biscuit tokens are Datalog-based: authority facts + checks in signed blocks, where each block can only *add constraints*.

### A.3.1 Token structure

```
Biscuit := Authority-Block(signed by AS root key)
           ++ [ Attenuation-Block_1 (signed by block_0 ephemeral key) ]
           ++ [ Attenuation-Block_2 ... ]
           ++ Proof (final sealed signature)
```

### A.3.2 Authority block (minted by the Authorization Server)

```prolog
// ===== Authority block — signed by AS root keypair =====
// Facts: who this token authorizes and what it may do
agent("did:aip:1:z6MkpTHR8...");
principal("did:web:acme.com");
right("read", "mcp://crm.acme/*");
right("write", "mcp://crm.acme/contacts");
issued(2026-08-10T12:00:00Z);
// Revocation binding — the status list + this agent's bit index, sealed into
// the signed authority block so an offline verifier knows exactly which bit to
// check. REQUIRED; without it a verifier cannot resolve revocation for key-DIDs.
revocation("https://aip.dev/status/acme", 4200);

// Checks (must hold at verification time)
check if time($t), $t < 2026-08-10T12:05:00Z;          // 5-min TTL
check if resource($r), operation($op), right($op, $r); // op must be granted
```

> [!NOTE]
> The `revocation(list_url, index)` fact is part of the AS-signed authority block, so it is tamper-evident and travels with the token — a verifier does **not** depend on resolving the DID document to learn the index (critical for offline key-DIDs). The same `(list_url, index)` pair is also published in the DID document's `#revocation` service entry (§A.1.2) for online discovery; the two **MUST** agree. `authorization_details` in the OAuth-A request (§A.4.1) echoes the index the AS will bind, and the response is rejected if they diverge.

### A.3.3 Attenuation block (a parent agent narrows scope for a sub-agent)

```prolog
// ===== Attenuation block — appended by the delegating agent =====
// A sub-agent may ONLY write a single contact, and only for 60s, capped at $5.
check if resource("mcp://crm.acme/contacts");          // narrow resource
check if operation("write");                           // narrow op
check if time($t), $t < 2026-08-10T12:01:00Z;          // shorter TTL
check if spend_cents($c), $c <= 500;                   // hard spend cap
```

> [!IMPORTANT]
> **Attenuation is monotonic and cryptographic.** A block can add `check if …` (which can only *reduce* the set of allowed actions) but the Datalog evaluation requires **all** blocks' checks to pass. There is no primitive to *widen* authority — a compromised sub-agent cannot escalate. This is why we do not round-trip to a central authz server per hop.

### A.3.4 On-wire encoding

- Binary: Protobuf-serialized blocks + Ed25519 signatures, base64url for HTTP transport.
- Header: `Authorization: Biscuit <base64url-token>`
- Companion headers (bound into the request, verified against token facts):
  - `AIP-Idempotency-Key: 018f...` (required for `write`/`payment`)
  - `AIP-Trace-Id: 4bf92f3577b34da6a3ce929d0e0e4736`

### A.3.5 Third-party blocks (cross-org delegation)

When Agent A (Acme) delegates to Agent B (a different org) to act on a resource, B adds a block signed by **B's** key, and the token carries a *third-party request/response* so the verifier can confirm B's block without A pre-sharing B's key. This enables A↔B commerce (ARCHITECTURE §1.5) with a single verifiable token.

---

## A.4 OAuth-A Handshake (token issuance)

OAuth-A = OAuth 2.1 **client-credentials + RFC 9396 Rich Authorization Requests (RAR)**, where the client authenticates with a **DID-bound private-key JWT** (RFC 7523) instead of a static secret.

```mermaid
sequenceDiagram
    participant AG as Agent (did:aip)
    participant AS as Auth Server (did:web:aip.dev)
    participant RES as Resolver
    AG->>AS: POST /oauth/token (client_assertion = DID-JWT, authorization_details=RAR)
    AS->>RES: resolve did:aip -> pubkey
    RES-->>AS: DID document (#key-1)
    AS->>AS: verify assertion sig + check reputation/revocation + policy
    AS-->>AG: 200 { access_token: <Biscuit>, expires_in: 300, ... }
```

### A.4.1 Token request (concrete HTTP)

```http
POST /oauth/token HTTP/1.1
Host: auth.aip.dev
Content-Type: application/x-www-form-urlencoded

grant_type=client_credentials
&client_assertion_type=urn:ietf:params:oauth:client-assertion-type:jwt-bearer
&client_assertion=eyJhbGciOiJFZERTQSIsImtpZCI6ImRpZDphaXA6MTp6Nk1r...   // DID-JWT, see below
&authorization_details=%5B%7B%22type%22%3A%22aip_capability%22%2C...   // RAR, url-encoded
```

`client_assertion` (DID-JWT, decoded):

```jsonc
{ "alg":"EdDSA", "kid":"did:aip:1:z6MkpTHR8...#key-1" }
{
  "iss":"did:aip:1:z6MkpTHR8...", "sub":"did:aip:1:z6MkpTHR8...",
  "aud":"https://auth.aip.dev/oauth/token",
  "jti":"018f-nonce-...", "iat":1786800000, "exp":1786800060      // 60s, single-use
}
```

`authorization_details` (RFC 9396 RAR — the requested capability):

```jsonc
[{
  "type": "aip_capability",
  "actions": ["read", "write"],
  "locations": ["mcp://crm.acme/contacts"],
  "constraints": { "max_spend_cents": 500, "ttl_seconds": 300 },
  "on_behalf_of": "did:web:acme.com"
}]
```

### A.4.2 Token response

```jsonc
{
  "access_token": "EpAB...base64url-biscuit...",
  "token_type": "Biscuit",
  "expires_in": 300,
  "scope": "read:mcp://crm.acme/* write:mcp://crm.acme/contacts",
  "aip_trace_root": "4bf92f3577b34da6a3ce929d0e0e4736"
}
```

### A.4.3 Error responses (OAuth 2.1 + AIP extensions)

| HTTP | `error` | When |
|---|---|---|
| 400 | `invalid_request` | Malformed RAR / missing assertion |
| 401 | `invalid_client` | DID unresolvable, sig invalid, or key rotated out |
| 403 | `access_denied` | PDP denied requested scope (e.g. reputation < floor) |
| 403 | `agent_revoked` | StatusList shows agent credential revoked |
| 429 | `rate_limited` | Per-agent issuance rate exceeded |

---

## A.5 Verification Algorithm (at the Tool Server / PEP)

Runs **fully offline** except for a cached, TTL-bounded revocation bitstring.

```text
verify(request, biscuit) -> Permit | Deny(reason):
  1. PARSE biscuit; extract authority block B0 and attenuations B1..Bn.
  2. RESOLVE agent pubkey:
        if key-DID -> multibase-decode(agent-did)           // no network
        else       -> resolver cache (signed, TTL <= 300s)
  3. VERIFY signature chain:
        sig(B0) by AS_root_pubkey (pinned)
        sig(Bi) by Bi-1.ephemeral_pubkey                    // attenuation integrity
        sig(proof) seals the final block                    // non-forgeable
        FAIL -> Deny("sig_invalid")
  4. CHECK revocation:
        // read the (list_url, index) bound INTO the signed authority block (§A.3.2),
        // not from an external lookup — works offline for key-DIDs.
        (list_url, index) = biscuit.authority.revocation
        if list_url/index absent          -> Deny("no_revocation_binding") // fail closed
        if StatusList(list_url).bit(index) == 1 -> Deny("revoked")
  5. LOAD ambient facts from the actual request:
        time(now); resource(request.target); operation(request.side_effect);
        spend_cents(request.declared_spend); idempotency_key(request.key)
  6. EVALUATE Datalog: run all checks across B0..Bn against facts.
        if ANY check fails -> Deny("policy_check_failed:<which>")
  7. BIND request integrity:
        assert request.idempotency_key present iff side_effect in {write,payment}
        assert SPIFFE-SVID of caller sandbox matches biscuit.key_binding (if set)
  8. EMIT provenance span(decision, trace_id) to ledger (write-only)
  9. return Permit
```

> [!WARNING]
> **The AS root key is the single most sensitive secret in the system.** It **MUST** live in an HSM / KMS with quorum access, be rotated on a fixed schedule with an overlap window, and every signing operation **MUST** be logged to the provenance ledger. Compromise of this key = forgeable authority for the entire network.

### A.5.1 Key binding to the sandbox (anti-replay)

A stolen Biscuit is useless from a different executor if `key_binding.spiffe_id` is set: the verifier requires the caller to present a **SPIFFE SVID** (mTLS client cert) whose id matches the token's binding. Tokens for `payment`/`irreversible` side-effects **MUST** be sender-constrained this way (DPoP-style proof-of-possession is the fallback where mTLS is unavailable).

---

## A.6 Revocation — StatusList2021

```jsonc
// GET https://aip.dev/status/acme  (a VC wrapping a gzip+base64 bitstring)
{
  "type": ["VerifiableCredential", "StatusList2021Credential"],
  "issuer": "did:web:aip.dev",
  "credentialSubject": {
    "type": "StatusList2021", "statusPurpose": "revocation",
    "encodedList": "H4sIAAAA...zlib-compressed-131072-bit-string..."
  }
}
```

- One 128 KB bitstring covers **131,072** credentials; revoke by flipping a bit.
- Gateways cache the decoded bitstring; **push invalidation** via a fan-out bus flips the gateway's in-memory bloom deny-cache in **< 100 ms** for urgent revocations (compromised agent), with the StatusList as the durable source of truth.

---

## A.7 Identity Error Taxonomy

| Code | Class | Meaning | Caller action |
|---|---|---|---|
| `AIP-ID-401-SIG` | auth | Signature chain invalid | Re-mint token |
| `AIP-ID-403-REVOKED` | auth | Agent/credential revoked | Halt; escalate to principal |
| `AIP-ID-403-SCOPE` | authz | Requested op/resource not granted | Request narrower scope or JIT elevation |
| `AIP-ID-403-EXPIRED` | authz | TTL check failed | Re-mint |
| `AIP-ID-403-SPEND` | authz | `spend_cents` cap exceeded | HITL for budget increase |
| `AIP-ID-409-BINDING` | integrity | SPIFFE/DPoP binding mismatch | Re-issue on correct executor |
| `AIP-ID-503-RESOLVER` | infra | Resolver unavailable, handle DID | Retry w/ backoff; key-DIDs unaffected |

---

# Part B — Orchestration Engine (Service Interfaces)

## B.0 Component Topology

```mermaid
flowchart TB
    subgraph OE["Orchestration Engine (control plane)"]
        API[Orchestrator API<br/>gRPC/HTTP]
        PLAN[Planner]
        ROUTE[Router / Matcher]
        SAGA[Saga Coordinator]
        CB[Circuit-Breaker Registry]
    end
    API --> PLAN --> ROUTE
    ROUTE --> REG[(Registry /<br/>Capability Graph)]
    ROUTE --> PDP[Policy Decision Point]
    PLAN --> SAGA
    SAGA --> EXE[Executor Pool<br/>gVisor/Firecracker]
    EXE --> MCP[MCP Tool Servers]
    ROUTE <--> CB
    API -.spans.-> LED[(Provenance Ledger)]
    SAGA -.spans.-> LED
    PDP -.escalate.-> HITL[HITL Bus]
```

Internal services communicate over **gRPC** (protobuf, HTTP/2, mTLS with SPIFFE). The public agent-facing surface is gRPC **and** a JSON/HTTP transcoding gateway.

---

## B.1 Core Data Model (protobuf)

```protobuf
syntax = "proto3";
package aip.orchestration.v1;
import "google/protobuf/timestamp.proto";
import "google/protobuf/struct.proto";

// A unit of intent submitted by an agent.
message Intent {
  string trace_id       = 1;   // W3C traceparent-compatible 16-byte hex
  string agent_did      = 2;
  string goal           = 3;   // natural-language or structured intent
  google.protobuf.Struct structured_args = 4;
  Budget budget         = 5;
  Deadline deadline     = 6;
  ExecutionMode mode    = 7;   // SYNC | ASYNC | STREAM
  DeterminismPolicy determinism = 8;
}

message Budget {
  uint64 max_tokens     = 1;
  uint64 max_spend_cents= 2;
  uint32 max_hops       = 3;   // delegation depth ceiling (loop safety)
  uint32 max_tool_calls = 4;
}

message Deadline { google.protobuf.Timestamp hard = 1; uint32 soft_ms = 2; }
enum ExecutionMode { SYNC = 0; ASYNC = 1; STREAM = 2; }

// Pins that make a run replayable (ARCHITECTURE §1.4, §2.2).
message DeterminismPolicy {
  string model_version  = 1;
  float  temperature    = 2;
  uint64 seed           = 3;
  bool   record_external= 4;   // capture tool outputs as replay fixtures
}

// A candidate tool/agent that can satisfy a step.
message Candidate {
  string server_did     = 1;
  string tool_name      = 2;
  SideEffect side_effect= 3;
  uint64 cost_micros    = 4;   // declared per-call cost
  LatencySLO latency    = 5;
  double trust_score    = 6;   // 0..1 reputation
  double match_score    = 7;   // 0..1 semantic capability match
}
enum SideEffect { READ = 0; WRITE = 1; PAYMENT = 2; IRREVERSIBLE = 3; }
message LatencySLO { uint32 p50_ms = 1; uint32 p99_ms = 2; }

// One executed step, recorded to the ledger.
message ExecutionSpan {
  string span_id        = 1;
  string parent_span_id = 2;
  string trace_id       = 3;
  Candidate chosen      = 4;
  SpanStatus status     = 5;
  string idempotency_key= 6;
  bytes  input_hash     = 7;   // sha-256 of canonicalized input
  bytes  output_hash    = 8;
  uint64 tokens_used    = 9;
  uint64 spend_cents    = 10;
  uint32 latency_ms     = 11;
  repeated string fallbacks_tried = 12;
  google.protobuf.Timestamp ts = 13;
  bytes  merkle_prev    = 14;  // chain link
  bytes  signature      = 15;  // Ed25519 over the span
}
enum SpanStatus { SPAN_STATUS_UNSPECIFIED = 0; OK = 1; RETRIED = 2; FELL_BACK = 3; FAILED = 4; COMPENSATED = 5; ESCALATED = 6; }
```

---

## B.2 Orchestrator Service

```protobuf
service Orchestrator {
  // Submit an intent; SYNC returns the final result, ASYNC returns a handle,
  // STREAM emits spans as they complete.
  rpc Execute(Intent) returns (ExecutionResult);
  rpc ExecuteStream(Intent) returns (stream ExecutionEvent);

  // Lifecycle / introspection
  rpc GetRun(GetRunRequest) returns (RunState);
  rpc CancelRun(CancelRunRequest) returns (CancelAck);   // triggers saga compensation
  rpc Replay(ReplayRequest) returns (stream ExecutionEvent);  // deterministic re-exec
}

message ExecutionResult {
  string trace_id = 1;
  ResultStatus status = 2;      // SUCCEEDED | FAILED | PARTIAL | ESCALATED
  google.protobuf.Struct output = 3;
  Accounting accounting = 4;    // actual tokens + spend
  repeated ExecutionSpan spans = 5;
}
message Accounting { uint64 tokens = 1; uint64 spend_cents = 2; uint32 wall_ms = 3; uint32 hops = 4; }

message ExecutionEvent {
  oneof event {
    ExecutionSpan span      = 1;   // a step completed
    HITLRequest escalation  = 2;   // waiting on human approval
    ExecutionResult final   = 3;
    OrchestratorError error = 4;
  }
}

message ReplayRequest {
  string trace_id = 1;
  bool strict = 2;   // strict=true fails if any recorded external output diverges
}
```

### B.2.1 `Execute` semantics

- **SYNC** blocks up to `deadline.hard`; on timeout returns `PARTIAL` with spans completed so far and triggers compensation for any in-flight `WRITE`.
- **Idempotency:** `Execute` is idempotent on `(trace_id, intent_hash)`. Re-submitting an in-flight or completed trace returns the existing run (no double-execution).
- **Backpressure:** returns `RESOURCE_EXHAUSTED` (gRPC 8) with `retry_after_ms` when executor pools are saturated.

---

## B.3 Router / Matcher Service

```protobuf
service Router {
  rpc Match(MatchRequest) returns (MatchResponse);       // intent-step -> ranked candidates
  rpc Route(RouteRequest) returns (RouteDecision);       // pick + authorize a candidate
}

message MatchRequest {
  string step_intent = 1;
  google.protobuf.Struct required_input_schema = 2;   // JSON-Schema the tool must accept
  repeated string required_scopes = 3;
  RoutingObjective objective = 4;
}

// Weighted objective the router optimizes (weights sum to 1.0).
message RoutingObjective {
  double w_cost = 1; double w_latency = 2; double w_trust = 3; double w_match = 4;
  uint32 latency_budget_ms = 5;   // hard cap: candidates over p99 are filtered out
  uint64 cost_budget_micros = 6;
}

message MatchResponse { repeated Candidate candidates = 1; }   // sorted, best first

message RouteRequest { Candidate candidate = 1; SideEffect side_effect = 2; string agent_did = 3; }
message RouteDecision {
  Decision decision = 1;         // callers MUST reject DECISION_UNSPECIFIED
  string biscuit_attenuated = 2; // scoped token minted for this exact call
  string reason = 3;
}
// The zero value is UNSPECIFIED, never PERMIT — a missing/defaulted field (partial
// router, version skew) MUST fail closed, not silently authorize.
enum Decision { DECISION_UNSPECIFIED = 0; PERMIT = 1; REQUIRE_HITL = 2; DENY = 3; }
```

> [!IMPORTANT]
> **Authorization enums fail closed.** proto3 assigns the zero value to any omitted field, so a security-sensitive enum whose zero is `PERMIT` fails *open*. Every AIP decision enum reserves `*_UNSPECIFIED = 0`, and callers **MUST** treat `UNSPECIFIED` as `DENY`. The same rule applies to `SpanStatus` and any future permit/deny type.

### B.3.1 Capability-matching algorithm

```text
Match(step) ->
  1. EMBED step.intent -> q  (cached model, temp=0 for determinism)
  2. ANN over Capability Graph: top-K by cosine(q, tool_embedding)      // recall
  3. HARD FILTER (precision gates — any failure eliminates candidate):
       - JSON-Schema(tool.input) accepts step.required_input_schema
       - tool.required_scopes ⊆ agent granted scopes
       - tool.latency.p99 <= objective.latency_budget_ms
       - circuit_breaker(tool).state != OPEN
  4. SCORE each survivor:
       s = w_match*match + w_trust*trust
           - w_cost*norm(cost) - w_latency*norm(p99)
  5. RETURN candidates sorted by s desc  (plan cached by (intent_hash, tenant))
```

### B.3.2 Cost/latency optimization for multi-step plans

Multi-step plans are optimized as a **constrained shortest-path** over the capability graph: nodes are `(step, candidate)`, edge weight is the scored objective, with a global constraint that `Σ cost ≤ budget` and `Σ p99 ≤ deadline`. Solved greedily with a bounded look-ahead (beam width B), falling back to exhaustive search only when steps ≤ 4. Plans are memoized.

> [!NOTE]
> **Determinism vs. optimization tension.** Re-planning on live latency data breaks replay. Resolution: the *plan* is pinned at run start and recorded in the ledger; only *fallbacks* (triggered by real failures) diverge from the plan, and each fallback is itself recorded. Replay reuses recorded fallback decisions rather than re-optimizing.

---

## B.4 Fallback & Circuit-Breaker State Machine

Each `(tool, tenant)` pair has a breaker. Routing skips `OPEN` breakers; probes recover them.

```mermaid
stateDiagram-v2
    [*] --> CLOSED
    CLOSED --> OPEN: error_rate > 50% over 20 calls\nOR p99 > 3x SLO
    OPEN --> HALF_OPEN: after cool_down (exp backoff, 1s..60s)
    HALF_OPEN --> CLOSED: probe succeeds x3
    HALF_OPEN --> OPEN: probe fails
    CLOSED --> CLOSED: success
```

**Fallback chain execution:**

```text
invoke_with_fallback(step, candidates[]) ->
  for cand in candidates:                      // already ranked
    if breaker(cand).OPEN: continue
    // Re-authorize EACH candidate: the primary's token is scoped to the primary's
    // (server_did, tool, side_effect) and grants no authority over a different tool.
    dec = PDP.Route(RouteRequest{candidate: cand, side_effect: cand.side_effect, agent_did})
    if dec.decision == DENY or dec.decision == DECISION_UNSPECIFIED: continue  // fail closed
    if dec.decision == REQUIRE_HITL: escalate(step, cand); continue
    token = dec.biscuit_attenuated              // candidate-specific, minted for THIS call
    try:
      r = execute(cand, idempotency_key, token, timeout=cand.p99*1.5)
      breaker(cand).record_success(); return r
    catch Timeout | 5xx | ToolError:
      breaker(cand).record_failure()
      span.fallbacks_tried.append(cand); continue
    catch SchemaViolation | AuthDenied:        // NON-retryable
      return Fail(non_retryable)               // do NOT fall back on these
  return Fail(all_candidates_exhausted)
```

> [!NOTE]
> A scoped Biscuit is minted per invocation, so **fallback is not a token-reuse path**. Each candidate is independently authorized through the PDP before it is called — a fallback to a different server or tool receives a token scoped to *that* target (or is denied/escalated), never the primary's authority. The one-time `idempotency_key` is shared across the chain so exactly-once still holds for `WRITE`/`PAYMENT`.

- **Hedging** (opt-in for `READ`, latency-critical): fire the top-2 candidates in parallel after `p50`, take the first success, cancel the loser.
- **Never hedge or blind-retry `WRITE`/`PAYMENT`** — only retry when the idempotency key guarantees exactly-once, and never fan out duplicates.

---

## B.5 Saga Coordinator (stateful multi-agent workflows)

Stateful workflows use the **saga pattern**: each `WRITE`/`PAYMENT` step declares a compensation (from the tool manifest, ARCHITECTURE §1.3). On failure, completed steps are compensated in reverse order.

```protobuf
service SagaCoordinator {
  rpc BeginSaga(BeginSagaRequest) returns (SagaHandle);
  rpc RecordStep(RecordStepRequest) returns (StepAck);   // append forward step
  rpc Compensate(CompensateRequest) returns (CompensationResult); // reverse rollback
  rpc GetSaga(SagaHandle) returns (SagaState);
}

message SagaStep {
  string span_id = 1;
  Candidate forward = 2;
  string compensation_tool = 3;   // e.g. "crm.delete_contact"; empty = irreversible
  StepState state = 4;            // PENDING | DONE | COMPENSATING | COMPENSATED | FAILED
  bytes forward_input_hash = 5;
}
```

```mermaid
sequenceDiagram
    participant S as Saga Coordinator
    participant T1 as Tool A (write)
    participant T2 as Tool B (payment)
    participant T3 as Tool C (write) FAILS
    S->>T1: forward(create_order) -> DONE
    S->>T2: forward(charge) -> DONE
    S->>T3: forward(reserve_stock) -> FAILS
    Note over S: rollback in reverse
    S->>T2: compensate(refund)
    S->>T1: compensate(cancel_order)
    S-->>S: saga COMPENSATED, emit spans
```

> [!WARNING]
> **Irreversible steps gate the whole saga.** If any step has `compensation_tool = ""` (side_effect `IRREVERSIBLE`), the coordinator **MUST NOT** execute it until every prior step is confirmed *and* the step passes HITL. Once an irreversible step commits, later failures can only *forward-recover*, never roll back — the plan **MUST** be structured so irreversible steps are last.

---

## B.6 Interfaces to Adjacent Services

```protobuf
// Registry (Discovery) — read path used by Router.
service Registry {
  rpc Lookup(LookupRequest) returns (ManifestBundle);         // by server_did
  rpc SearchCapabilities(CapabilityQuery) returns (stream Candidate);
  rpc GetManifestVersion(VersionQuery) returns (ManifestVersion);  // pinned for replay
}

// Policy Decision Point — called before every side-effecting invocation.
service PolicyDecisionPoint {
  rpc Authorize(AuthorizeRequest) returns (AuthorizeResponse);  // PERMIT/HITL/DENY + attenuated token
  rpc CheckBudget(BudgetQuery) returns (BudgetState);           // cumulative spend/token window
}

// Provenance Ledger — write-only from the engine's perspective.
service Ledger {
  rpc AppendSpan(ExecutionSpan) returns (AppendAck);   // returns merkle root + seq
  rpc GetTrace(TraceQuery) returns (stream ExecutionSpan);  // read path for Replay
}

// HITL bus — escalation + resume.
service HumanInTheLoop {
  rpc Escalate(HITLRequest) returns (EscalationHandle);
  rpc AwaitDecision(EscalationHandle) returns (HITLDecision);  // long-poll / stream
}
```

---

## B.7 End-to-End Sequence (one side-effecting step)

```mermaid
sequenceDiagram
    participant AG as Agent
    participant O as Orchestrator
    participant R as Router
    participant REG as Registry
    participant PDP as PDP
    participant EX as Executor
    participant TS as Tool Server
    participant L as Ledger

    AG->>O: Execute(Intent{goal, budget, deadline, determinism})
    O->>R: Match(step, schema, scopes, objective)
    R->>REG: SearchCapabilities(query)
    REG-->>R: candidates[]
    R-->>O: ranked candidates
    O->>PDP: Authorize(top candidate, side_effect=WRITE)
    alt PERMIT
        PDP-->>O: PERMIT + attenuated Biscuit
        O->>EX: invoke(cand, idem_key, token, timeout)
        EX->>TS: MCP call (verify token offline §A.5)
        TS-->>EX: result
        EX-->>O: result
        O->>L: AppendSpan(OK, hashes, cost)
        O-->>AG: ExecutionResult{SUCCEEDED, accounting}
    else REQUIRE_HITL
        PDP-->>O: REQUIRE_HITL
        O->>AG: ExecutionEvent{escalation}
        Note over O: run parks until signed approval, then resumes
    end
```

---

## B.8 Error Taxonomy & gRPC Status Mapping

| AIP code | gRPC status | Retryable? | Meaning |
|---|---|---|---|
| `AIP-OR-INTENT-INVALID` | `INVALID_ARGUMENT` (3) | No | Malformed intent / schema |
| `AIP-OR-NO-CANDIDATE` | `NOT_FOUND` (5) | No | No tool matches capability + scope |
| `AIP-OR-DENIED` | `PERMISSION_DENIED` (7) | No | PDP denied |
| `AIP-OR-BUDGET` | `RESOURCE_EXHAUSTED` (8) | No | Token/spend/hop ceiling hit |
| `AIP-OR-ESCALATED` | `FAILED_PRECONDITION` (9) | After approval | Awaiting HITL |
| `AIP-OR-TOOL-TIMEOUT` | `DEADLINE_EXCEEDED` (4) | Yes (idem) | Tool exceeded deadline; fell back |
| `AIP-OR-ALL-FALLBACKS` | `UNAVAILABLE` (14) | Yes (backoff) | Every candidate failed |
| `AIP-OR-SAGA-COMPENSATED` | `ABORTED` (10) | No | Workflow rolled back cleanly |
| `AIP-OR-SAGA-STUCK` | `INTERNAL` (13) | No | Compensation failed — manual intervention |

> [!IMPORTANT]
> **`AIP-OR-SAGA-STUCK` is a page-the-human event.** A failed compensation means the system is in a partially-committed state it could not automatically undo. It **MUST** emit a high-severity provenance span, freeze the saga, and route to HITL with the full forward/compensation history. This is the one orchestration failure that is never silently retried.

---

## B.9 Determinism & Replay Contract

The tuple that guarantees exact replay (ARCHITECTURE §1.4/§2.2):

```
replay_key = H(
  model_version, temperature, seed,
  ordered[ manifest_version(server_did) for each candidate ],
  ordered[ retrieved_context_id ],
  ordered[ recorded_external_output_hash ]
)
```

- `Replay(trace_id, strict=true)` re-executes deterministic steps and **substitutes recorded external outputs** for tool calls (does not re-hit live tools). If any recomputed `input_hash` diverges from the ledger, replay **fails closed** — this is the tamper/regression detector.
- `strict=false` re-hits live tools (for "would this pass today?" diagnostics) and reports diffs instead of failing.

---

## B.10 Non-Functional Targets (SLOs)

| Path | Target | Notes |
|---|---|---|
| Router `Match` (cache hit) | p99 < 15 ms | Plan memoized |
| Router `Match` (cold) | p99 < 120 ms | ANN + schema filter |
| PDP `Authorize` | p99 < 25 ms | Datalog eval + budget check |
| Ledger `AppendSpan` | p99 < 40 ms | Async-batched Merkle append |
| End-to-end overhead (excl. tool) | p99 < 200 ms | Sum of control-plane hops |
| Executor cold start | < 150 ms | Firecracker w/ warm pool |

---

## Appendix — Reference Header Set (single tool invocation)

```http
POST /mcp/crm.acme/contacts HTTP/1.1
Host: crm.acme.example
Authorization: Biscuit EpAB...attenuated...
AIP-Trace-Id: 4bf92f3577b34da6a3ce929d0e0e4736
AIP-Span-Id: 00f067aa0ba902b7
AIP-Idempotency-Key: 018f2c9a-7b1e-7c3a-9f21-2a4d6e8b0c11
AIP-Declared-Spend-Cents: 120
AIP-Determinism: model=frontier-2026.07;temp=0;seed=42
Content-Type: application/json
```
