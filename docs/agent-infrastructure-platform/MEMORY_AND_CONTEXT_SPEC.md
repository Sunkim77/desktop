<!--
  Document:  AIP Implementation Spec — Memory & Context Service
  Status:    Draft
  Version:   1.0.0
  Date:      2026-08-10
  Owner:     Principal AI Systems Architect
  Parent:    ./ARCHITECTURE.md (§1.2 Memory & Context)
  Siblings:  ./IDENTITY_AND_ORCHESTRATION_SPEC.md
  Changelog:
    1.0.0 (2026-08-10) — Initial deep-dive: storage topology, memory record model,
                         hybrid retrieval API + rank-fusion algorithm, reconciliation-
                         on-write path, GDPR erasure/tombstone protocol with signed
                         deletion receipts, isolation & determinism contracts.
-->

# AIP Implementation Spec — Memory & Context Service

| | |
|---|---|
| **Version** | 1.0.0 |
| **Status** | Draft |
| **Last updated** | 2026-08-10 |
| **Parent doc** | [`ARCHITECTURE.md`](./ARCHITECTURE.md) §1.2 |
| **Siblings** | [`IDENTITY_AND_ORCHESTRATION_SPEC.md`](./IDENTITY_AND_ORCHESTRATION_SPEC.md) |
| **Scope** | Storage model, retrieval API, write/reconciliation path, GDPR erasure protocol |

> [!IMPORTANT]
> This spec is **normative** (RFC 2119 keywords). The Memory service is the platform's highest-liability layer: every embedding is a copy of user data, so the **delete path is specified before the read path is trusted in production**. Two invariants dominate every decision here: **(1) per-principal isolation is a cryptographic boundary, never a filter; (2) every stored fact carries a verifiable provenance origin — no fact enters memory anonymously.**

---

## 0. Position in the Stack

```mermaid
flowchart LR
    ORCH[Orchestrator] -- Retrieve/Write --> MEM[Memory & Context Service]
    MEM --> VEC[(Vector Store)]
    MEM --> KG[(Knowledge Graph)]
    MEM --> KV[(State / KV)]
    MEM -- provenance spans --> LED[(Provenance Ledger)]
    MEM -- MEMORY_CONFLICT / erasure receipt --> BUS[Event Bus]
    PDP[PDP] -. scope check .-> MEM
```

The service is **stateless compute** in front of three stateful stores; it never trusts the caller's asserted identity — every request carries the Biscuit capability token (see Identity spec §A.3) and is scope-checked against the PDP before any store is touched.

---

# Part A — Storage Model

## A.1 Three stores, one partition key

| Store | Engine class | Holds | Consistency | Query shape |
|---|---|---|---|---|
| **Vector** | HNSW (hot) → DiskANN (cold), PQ/SQ quantized | Episodic memories, embedded chunks | Eventual | k-NN semantic |
| **Knowledge Graph** | Property graph, temporal edges | Entities, relations, ground-truth facts | Strong (per-tenant) | traversal / pattern |
| **State / KV** | MVCC KV (FoundationDB-class) | Session state, checkpoints, replay seeds | Strong, linearizable | exact key / range |

> [!IMPORTANT]
> **The partition key is `pk = H(principal_did ‖ tenant_id)` and it is applied at the storage-engine level, not the query level.** Each principal's vectors live in a *physically separate index namespace*, KG data in a per-tenant subgraph, KV in a keyspace prefix. Cross-principal recall is impossible by construction, not by a `WHERE` clause a bug could omit. Sharing across principals requires an explicit VC-backed grant that mints a *scoped read view*, logged to the ledger.

## A.2 Memory record model (protobuf)

```protobuf
syntax = "proto3";
package aip.memory.v1;
import "google/protobuf/timestamp.proto";
import "google/protobuf/struct.proto";

// The canonical unit written to and retrieved from memory.
message MemoryRecord {
  string record_id       = 1;   // uuidv7 (time-sortable)
  Partition partition    = 2;   // principal_did + tenant + agent scope
  MemoryTier tier        = 3;   // WORKING | EPISODIC | SEMANTIC | ARCHIVAL
  MemoryKind kind        = 4;   // OBSERVATION | FACT | PREFERENCE | ENTITY | RELATION
  string content         = 5;   // canonical text (source of embedding)
  repeated float embedding = 6; // omitted on wire when kind=RELATION
  google.protobuf.Struct structured = 7; // KG payload for FACT/ENTITY/RELATION

  Provenance provenance  = 8;   // REQUIRED — where this fact came from
  Salience salience      = 9;   // decay + access stats
  DataClass data_class   = 10;  // PUBLIC | PII | PHI | SECRET  (drives residency + erasure)
  string residency_region= 11;  // e.g. "eu-west" — hard routing constraint
  google.protobuf.Timestamp created = 12;
  google.protobuf.Timestamp valid_from = 13;  // temporal validity (KG)
  google.protobuf.Timestamp valid_to   = 14;  // null = currently true
  RecordState state      = 15;  // ACTIVE | SUPERSEDED | TOMBSTONED | PURGED
}

message Partition { string principal_did = 1; string tenant_id = 2; string agent_scope = 3; }
enum MemoryTier { WORKING = 0; EPISODIC = 1; SEMANTIC = 2; ARCHIVAL = 3; }
enum MemoryKind { OBSERVATION = 0; FACT = 1; PREFERENCE = 2; ENTITY = 3; RELATION = 4; }
enum DataClass  { PUBLIC = 0; PII = 1; PHI = 2; SECRET = 3; }
enum RecordState{ ACTIVE = 0; SUPERSEDED = 1; TOMBSTONED = 2; PURGED = 3; }

// Every fact MUST cite its origin (anti-poisoning, ARCHITECTURE §5.1).
message Provenance {
  string trace_id     = 1;   // the run that produced this memory
  string span_id      = 2;
  string source_tool  = 3;   // e.g. "mcp://crm.acme/contacts" or "user_input"
  string author_did   = 4;   // agent that wrote it
  double confidence   = 5;   // 0..1 as asserted by the writer
  bytes  input_hash   = 6;   // sha-256 of the evidence
}

message Salience {
  double base_score   = 1;   // writer-assigned importance
  uint32 access_count = 2;
  google.protobuf.Timestamp last_access = 3;
  double half_life_days = 4; // decay constant for this record
}
```

## A.3 Tiering & salience decay

Records flow across tiers by access, not by age alone.

```mermaid
stateDiagram-v2
    [*] --> WORKING
    WORKING --> EPISODIC: run ends, persist
    EPISODIC --> SEMANTIC: accessed N times or reconciled
    EPISODIC --> ARCHIVAL: salience < floor (decayed)
    SEMANTIC --> ARCHIVAL: valid_to set (no longer true)
    ARCHIVAL --> [*]: TTL + no access -> eligible for purge
```

Effective retrieval score applies **exponential decay** so stale-but-unaccessed episodic memories fade:

```
salience_now = base_score * 0.5 ^ (age_days / half_life_days) * (1 + log2(1 + access_count))
```

> [!NOTE]
> **Promotion to SEMANTIC is a write to the KG, not a copy in the vector store.** A memory accessed repeatedly is *reconciled into a structured fact* (entity-resolved, deduped) rather than left as N near-duplicate embeddings. This keeps the vector index small and the KG authoritative — the vector store is for recall, the KG is for truth.

---

# Part B — Retrieval API

## B.1 Service definition (gRPC)

```protobuf
service Memory {
  // Read path
  rpc Retrieve(RetrieveRequest) returns (RetrieveResponse);
  rpc AssembleContext(ContextRequest) returns (ContextWindow); // retrieval + token-budget packing

  // Write path
  rpc Write(WriteRequest) returns (WriteAck);                  // triggers reconciliation
  rpc Reconcile(ReconcileRequest) returns (ReconcileResult);   // explicit re-resolve

  // Compliance / lifecycle
  rpc Forget(ForgetRequest) returns (ForgetReceipt);           // GDPR erasure (Part D)
  rpc Snapshot(SnapshotRequest) returns (MemorySnapshot);      // point-in-time inspection
}

message RetrieveRequest {
  Partition partition   = 1;   // enforced == token subject; mismatch -> PERMISSION_DENIED
  string query          = 2;
  repeated float query_embedding = 3; // optional; server embeds if absent (temp=0)
  RetrievalKnobs knobs  = 4;
  string trace_id       = 5;   // for determinism logging
}

message RetrievalKnobs {
  uint32 k              = 1;   // final result count
  double w_semantic     = 2;   // fusion weights (normalized server-side)
  double w_graph        = 3;
  double w_recency      = 4;
  double w_trust        = 5;   // provenance.confidence * author reputation
  bool   include_superseded = 6; // default false
  double min_confidence = 7;   // drop low-confidence facts
  RetrievalMode mode    = 8;   // SEMANTIC | GRAPH | HYBRID (default HYBRID)
}
enum RetrievalMode { HYBRID = 0; SEMANTIC = 1; GRAPH = 2; }

message RetrieveResponse {
  repeated ScoredRecord records = 1;
  RetrievalTrace trace = 2;    // exact IDs + weights (recorded for replay, §B.4)
}
message ScoredRecord { MemoryRecord record = 1; double fused_score = 2; ScoreBreakdown parts = 3; }
message ScoreBreakdown { double semantic = 1; double graph = 2; double recency = 3; double trust = 4; }
```

## B.2 Hybrid retrieval algorithm

Three retrievers run **in parallel**, then results are fused. No barrier stalls a fast retriever behind a slow one; fusion consumes whatever returned within the sub-deadline.

```mermaid
flowchart LR
    Q[query + partition + knobs] --> EMB[embed q<br/>temp=0, cached]
    EMB --> P{fan-out}
    P --> V[Vector k-NN<br/>partition namespace]
    P --> G[KG traversal<br/>entity-linked expansion]
    P --> K[KV exact/state lookup]
    V & G & K --> F[Reciprocal Rank Fusion<br/>+ recency + trust reweight]
    F --> DEDUP[dedupe by entity/hash]
    DEDUP --> TOPK[top-k]
    TOPK --> TRACE[emit RetrievalTrace to ledger]
```

```text
Retrieve(req) ->
  0. AUTHZ: assert req.partition == token.subject_partition        // else PERMISSION_DENIED
            assert scope grants read on partition                  // via PDP cache
  1. q = req.query_embedding ?? embed(req.query)                   // deterministic, cached
  2. PARALLEL (deadline = knobs.soft_ms):
       Sv = VectorStore.knn(pk, q, k*4)                            // over-fetch for fusion
       Sg = KG.linked_subgraph(pk, entities(req.query), depth<=2)  // relational recall
       Sk = KV.get_state(pk, keys(req.query))                      // exact/session facts
  3. FILTER each set: state==ACTIVE (unless include_superseded),
                      confidence >= min_confidence,
                      valid_to == null OR query_time in [valid_from, valid_to]
  4. FUSE via Reciprocal Rank Fusion:
       rrf(d) = Σ_retriever  1 / (60 + rank_retriever(d))
       score(d) = w_sem*rrf_sem + w_graph*rrf_graph
                  + w_recency*decay(d) + w_trust*(conf(d)*rep(author(d)))
  5. DEDUPE: collapse records sharing entity_id or input_hash; keep highest score,
             union their provenance (multi-source corroboration raises trust)
  6. TAKE top-k; build RetrievalTrace{ record_ids[], weights, q_hash, retriever_latencies }
  7. APPEND RetrievalTrace to provenance ledger (write-only)
  8. return records + trace
```

> [!TIP]
> **Reciprocal Rank Fusion (RRF) over score normalization.** Vector cosine and graph relevance are not on comparable scales; normalizing them invites subtle bias. RRF fuses on *rank*, is parameter-light, and is robust when one retriever returns nothing (a cold KG or empty session). The `60` constant is the standard RRF dampener.

## B.3 Context assembly (token-budget packing)

`AssembleContext` turns retrieved records into the actual prompt context, deterministically and under a hard token budget.

```protobuf
message ContextRequest {
  RetrieveRequest retrieval = 1;
  uint32 token_budget = 2;      // hard cap
  PackStrategy strategy = 3;    // RELEVANCE_FIRST | RECENCY_FIRST | DIVERSITY
}
message ContextWindow {
  string assembled_text = 1;
  repeated string included_record_ids = 2;  // exact provenance of the context
  repeated string dropped_record_ids = 3;   // logged, not silent (ARCHITECTURE §5.2)
  uint32 tokens_used = 4;
  bytes  context_hash = 5;      // part of the replay key
}
```

```text
AssembleContext ->
  records = Retrieve(...)
  sort by strategy; greedily add records while tokens_used + cost(record) <= budget
  for each dropped record: append to dropped_record_ids   // NEVER silently truncate
  context_hash = H(canonical(included_record_ids ‖ order))
  emit context_hash to ledger (feeds Orchestrator replay_key)
```

## B.4 Determinism contract

- Embedding uses a pinned model at `temperature=0`; identical `(query, pk)` → identical `q`.
- `RetrievalTrace.record_ids` + fusion weights + `context_hash` are recorded in the ledger. On `Orchestrator.Replay` (Identity/Orch spec §B.9), retrieval is **not re-run against live stores** — the recorded record set is replayed, so a memory written *after* the original run cannot alter the replay. Divergence in `context_hash` fails a strict replay closed.

---

# Part C — Write Path: Reconciliation, not Append

Naïve append accumulates contradictions ("poisoned memory"). Every write is **entity-resolved and conflict-checked** against the KG before it lands.

```mermaid
flowchart TD
    W[Write MemoryRecord] --> AZ{authz + partition ok?}
    AZ -- no --> DENY[PERMISSION_DENIED]
    AZ -- yes --> PROV{provenance present<br/>& confidence >= floor?}
    PROV -- no --> REJ[INVALID_ARGUMENT: unsourced fact]
    PROV -- yes --> ER[Entity Resolution<br/>link to KG entity]
    ER --> CF{contradicts an<br/>ACTIVE fact?}
    CF -- no --> UP[upsert: embed + index + KG edge]
    CF -- yes --> RES[Conflict Resolution]
    RES --> DEC{resolvable by<br/>recency/authority/confidence?}
    DEC -- yes --> SUP[mark old SUPERSEDED,<br/>set valid_to, insert new]
    DEC -- no --> EMIT[emit MEMORY_CONFLICT event<br/>park fact as PENDING]
    UP & SUP --> LOG[provenance span to ledger]
    EMIT --> HITL[route to HITL / owning agent]
```

## C.1 Write semantics

```protobuf
message WriteRequest {
  MemoryRecord record = 1;      // provenance REQUIRED
  WritePolicy policy = 2;
}
message WritePolicy {
  // NOTE: authority is NOT accepted from the writer — it is derived server-side
  // (see C.2). A writer may only REQUEST supersede intent; the service decides.
  bool   request_supersede = 1;  // intent to retire a prior fact (subject to authority check)
  bool   dedupe = 2;             // collapse near-duplicates (default true)
}
message WriteAck {
  string record_id = 1;
  WriteOutcome outcome = 2;      // STORED | DEDUPED | SUPERSEDED_PRIOR | CONFLICT_PARKED
  repeated string superseded_ids = 3;
  string conflict_event_id = 4;  // set when outcome=CONFLICT_PARKED
}
```

## C.2 Conflict resolution order

A contradiction on the same `(entity, attribute)` is resolved by the first rule that decides. **The `authority` used here is computed server-side — never taken from the write request** (see the callout below):

1. **Temporal validity** — a fact with a later `valid_from` supersedes (sets `valid_to` on the old).
2. **Authority** — higher *derived* authority wins (e.g. system-of-record tool > inferred observation).
3. **Confidence** — higher `provenance.confidence`.
4. **Corroboration** — more independent sources win.
5. **Unresolved** → `MEMORY_CONFLICT` event; the new fact is stored `state=PENDING` (never silently overwrites and never silently drops), and the owning agent/human is notified.

> [!WARNING]
> **Authority is derived, not asserted.** A writer cannot hand the service its own authority score — otherwise any agent with write scope could set it arbitrarily high, flip `supersede`, and retire a system-of-record fact, defeating the poisoning defense while passing normal scope checks. The service computes authority server-side from **authenticated** inputs only:
> ```
> authority(write) = f(
>   source_tier(provenance.source_tool),   // system-of-record > integration > inferred/observation
>   reputation(provenance.author_did),     // from the reputation service, not the request
>   data_class, partition_policy           // per-tenant policy (which sources may supersede which)
> )
> ```
> A `request_supersede` write is honored **only if** the derived authority ≥ the incumbent fact's authority; otherwise it parks as `MEMORY_CONFLICT`. `provenance` is signed/attributable (§A.2), so it cannot be forged to inflate the score.

> [!WARNING]
> **A write can never delete the evidence it overturned.** Superseding sets `state=SUPERSEDED` + `valid_to`; the prior fact and its provenance remain queryable (with `include_superseded=true`) for audit and deterministic replay. Only the erasure protocol (Part D) removes data, and it does so with a receipt.

---

# Part D — GDPR Erasure / Tombstone Protocol

The hardest problem in agent memory: a "right to be forgotten" request must purge a subject's data across **vector + KG + KV + any derived embeddings + the archival tier**, prove it happened, and *not* corrupt the tamper-evident ledger (which must never be mutated).

## D.1 Design constraints

- **Erasure is asynchronous but bounded** — acknowledged immediately, completed within a policy SLA (default **30 days**, GDPR-compliant), with progress observable.
- **The provenance ledger is append-only** — we do **not** delete ledger spans. Instead, content-bearing spans reference memory by *hash*; erasure removes the pre-image, leaving the hash (a "crypto-shredding" model). The ledger stays intact; the data behind the hash becomes irrecoverable.
- **A signed, verifiable receipt** is the artifact the data subject / regulator receives.

## D.2 Erasure flow

```mermaid
sequenceDiagram
    participant REQ as Requester (subject/DPO)
    participant M as Memory Service
    participant IDX as Stores (Vec/KG/KV)
    participant COMP as Compactor
    participant L as Ledger
    REQ->>M: Forget(subject_selector, scope, legal_basis)
    M->>M: authz (controller or subject VC) + resolve affected record_ids
    M->>IDX: mark records TOMBSTONED (soft, immediate) + drop from live index
    M-->>REQ: ForgetReceipt{status=ACCEPTED, job_id, eta}
    Note over M,COMP: async, within SLA
    COMP->>IDX: hard-purge pre-images (vector rows, KG nodes/edges, KV values)
    COMP->>IDX: re-index affected vector shards (remove residual centroids)
    COMP->>IDX: shred per-record encryption keys (crypto-erase archival + backups)
    COMP->>L: append ErasureAttestation (hashes purged, counts) — signed
    COMP-->>REQ: ForgetReceipt{status=COMPLETED, merkle_proof, signature}
```

## D.3 API & receipt formats

```protobuf
message ForgetRequest {
  SubjectSelector selector = 1;   // by principal_did, entity_id, or data_class+region
  ErasureScope scope = 2;         // ALL | PII_ONLY | PHI_ONLY | SINGLE_ENTITY
  string legal_basis = 3;         // "gdpr_art17" | "user_request" | "retention_expiry"
  string requester_did = 4;       // must be controller or hold subject-erasure VC
}
enum ErasureScope { ALL = 0; PII_ONLY = 1; PHI_ONLY = 2; SINGLE_ENTITY = 3; }

message ForgetReceipt {
  string job_id = 1;
  ErasureStatus status = 2;       // ACCEPTED | IN_PROGRESS | COMPLETED | PARTIAL_FAILED
  uint64 records_tombstoned = 3;
  uint64 records_purged = 4;
  repeated StorePurge per_store = 5;   // per vector/KG/KV counts
  google.protobuf.Timestamp accepted_at = 6;
  google.protobuf.Timestamp completed_at = 7;
  bytes  merkle_proof = 8;        // inclusion proof of the ErasureAttestation
  bytes  signature = 9;           // Ed25519 by the Memory service key
}
message StorePurge { string store = 1; uint64 purged = 2; bytes coverage_hash = 3; }
```

Signed **deletion receipt** the subject can independently verify:

```jsonc
{
  "type": "AIPErasureReceipt/1",
  "job_id": "erase-018f3c...",
  "subject": "did:web:user-alice.example",     // or hashed subject id
  "legal_basis": "gdpr_art17",
  "scope": "ALL",
  "result": {
    "records_tombstoned": 412,
    "records_purged": 412,
    "per_store": [
      { "store": "vector", "purged": 388, "coverage_hash": "0x9a1e..." },
      { "store": "kg",     "purged": 19,  "coverage_hash": "0x4c77..." },
      { "store": "kv",     "purged": 5,   "coverage_hash": "0x0be2..." }
    ],
    "key_shred": { "archival": true, "backups": true, "method": "per_record_AES_key_destroy" }
  },
  "attestation": {
    "ledger_seq": 1889423,
    "merkle_root": "0x7f2c...",
    "merkle_proof": ["0xa1...","0xb2...","0xc3..."],   // path to root
    "issued_at": "2026-08-24T09:12:00Z",
    "issuer": "did:web:aip.dev#memory-signer",
    "alg": "EdDSA",
    "signature": "z3Jk...multibase-sig"
  }
}
```

> [!IMPORTANT]
> **Crypto-shredding makes "delete from backups" tractable.** Every record is encrypted with a per-record data key; the data key is wrapped by a per-subject key. Erasure destroys the subject/record keys, rendering all ciphertext — including in immutable backups and the archival tier — permanently unrecoverable **without** rewriting the backups. The `coverage_hash` proves *which* records were in scope so the receipt is auditable against the tombstone set.

## D.4 Edge cases the protocol MUST handle

| Case | Handling |
|---|---|
| Subject data entangled in a **corroborated fact** shared with another principal | Erase the subject's *contribution/provenance edge* and re-derive the fact; if it can't stand without the subject's data, tombstone it and emit `MEMORY_CONFLICT` to owners |
| Erasure vs. **legal hold / retention obligation** | `legal_basis` checked against retention policy; conflicting holds return `PARTIAL_FAILED` with the withheld record class and the governing rule cited |
| Data already in a **model's context** mid-run | Erasure tombstones the record; in-flight runs finish on already-fetched context, but the record is absent from all subsequent retrievals and replays |
| **Ledger references** to purged content | Ledger keeps the hash; pre-image is gone (crypto-shredded). Ledger integrity (Merkle chain) is preserved — the erasure is itself a ledger event |
| Erasure of a **residency-pinned** (`eu-west`) record | Purge executes in-region; the receipt records the region so cross-border processing is provably avoided |

---

# Part E — Isolation, Consistency & Security

- **Isolation:** partition namespaces are enforced in the storage engine (Part A.1). A retrieval whose `partition` ≠ the Biscuit token subject is rejected `PERMISSION_DENIED` *before* any index is touched — the query never reaches another principal's data.
- **Encryption:** at rest, per-record AES-GCM keys wrapped per-subject (enables crypto-shredding); in transit, mTLS/SPIFFE. Embeddings of `PII`/`PHI` records are stored only in the subject's isolated namespace and are **never** placed in any shared/global index.
- **Consistency model:** KG and KV are strongly consistent per tenant (writes are read-your-writes within a partition). The vector index is eventually consistent — a just-written EPISODIC memory becomes retrievable within a bounded lag (`p99 < 2s`); the write path returns the `record_id` immediately and the KG edge (strong) is the authoritative anchor in the interim.
- **Poisoning defense:** unsourced writes are rejected (Part C); every retrieved fact carries `provenance` so a downstream agent can weight or discard low-trust origins (ARCHITECTURE §5.1).

---

# Part F — Error Taxonomy & SLOs

## F.1 Errors

| AIP code | gRPC status | Meaning | Caller action |
|---|---|---|---|
| `AIP-MEM-403-PARTITION` | `PERMISSION_DENIED` (7) | Partition ≠ token subject | Fix scope; do not retry |
| `AIP-MEM-400-UNSOURCED` | `INVALID_ARGUMENT` (3) | Write missing provenance | Attach source + confidence |
| `AIP-MEM-409-CONFLICT` | `ABORTED` (10) | Unresolved contradiction, parked | Inspect `conflict_event_id` / HITL |
| `AIP-MEM-404-RECORD` | `NOT_FOUND` (5) | Record tombstoned/purged | Treat as absent |
| `AIP-MEM-425-INDEXLAG` | `FAILED_PRECONDITION` (9) | Read-after-write before vector index catch-up | Retry ≤ 2s or read KG anchor |
| `AIP-MEM-451-RESIDENCY` | `FAILED_PRECONDITION` (9) | Write/read violates residency region | Route to correct region |
| `AIP-MEM-207-PARTIAL-ERASE` | `OK` w/ `PARTIAL_FAILED` | Erasure blocked by legal hold | Review withheld class in receipt |

## F.2 Service-level objectives

| Path | Target | Notes |
|---|---|---|
| `Retrieve` HYBRID (warm) | p99 < 80 ms | parallel retrievers, RRF fusion |
| `AssembleContext` | p99 < 120 ms | retrieval + packing |
| `Write` (no conflict) | p99 < 60 ms | embed + KG upsert; vector index async |
| Read-after-write visibility | p99 < 2 s | vector index lag ceiling |
| `Forget` acknowledgement | < 500 ms | tombstone + drop-from-index (soft) |
| `Forget` full completion | ≤ 30 days (SLA) | hard purge + re-index + key shred + receipt |

---

## Appendix — Reference: a fact's full lifecycle

```mermaid
stateDiagram-v2
    [*] --> PENDING: Write (conflict parked)
    [*] --> ACTIVE: Write (clean)
    PENDING --> ACTIVE: conflict resolved (HITL/rule)
    ACTIVE --> SUPERSEDED: newer authoritative fact
    SUPERSEDED --> ACTIVE: correction reinstates
    ACTIVE --> TOMBSTONED: Forget()
    SUPERSEDED --> TOMBSTONED: Forget()
    TOMBSTONED --> PURGED: compactor + key-shred
    PURGED --> [*]: hash remains in ledger, pre-image gone
```
