<!--
  Document:  AIP Implementation Spec — Payments & Transactions
  Status:    Draft
  Version:   1.0.0
  Date:      2026-08-10
  Owner:     Principal AI Systems Architect
  Parent:    ./ARCHITECTURE.md (§1.5 Payments & Transactions)
  Siblings:  ./IDENTITY_AND_ORCHESTRATION_SPEC.md, ./MEMORY_AND_CONTEXT_SPEC.md
  Changelog:
    1.0.0 (2026-08-10) — Initial deep-dive: money model & rails, spend-caveat
                         enforcement, escrow state machine, cryptographic settlement
                         ledger (double-entry + Merkle), reversal/saga integration,
                         compliance (KYC/AML), error taxonomy, SLOs.
-->

# AIP Implementation Spec — Payments & Transactions

| | |
|---|---|
| **Version** | 1.0.0 |
| **Status** | Draft |
| **Last updated** | 2026-08-10 |
| **Parent doc** | [`ARCHITECTURE.md`](./ARCHITECTURE.md) §1.5 |
| **Siblings** | [`IDENTITY_AND_ORCHESTRATION_SPEC.md`](./IDENTITY_AND_ORCHESTRATION_SPEC.md), [`MEMORY_AND_CONTEXT_SPEC.md`](./MEMORY_AND_CONTEXT_SPEC.md) |
| **Scope** | Spend-caveat enforcement, escrow state machine, cryptographic settlement ledger |

> [!IMPORTANT]
> This spec is **normative** (RFC 2119). Money is the one layer where a bug is a *direct financial loss*, so the design is deliberately conservative: **(1) every payment is authorized by a hard, cryptographic spend caveat — default authority is $0; (2) exactly-once settlement via idempotency keys and a double-entry ledger that must always balance; (3) no autonomous execution of an irreversible payment above threshold — it is gated by HITL by construction.** Correctness and auditability outrank throughput here.

---

## 0. Position in the Stack

```mermaid
flowchart LR
    ORCH[Orchestrator] -- Authorize/Charge --> PAY[Payments Service]
    PDP[PDP] -- spend caveat + budget --> PAY
    PAY --> ESC[Escrow Coordinator]
    PAY --> RAIL[Rail Adapters<br/>prepaid / stablecoin / card / ACH]
    PAY --> SL[(Settlement Ledger<br/>double-entry + Merkle)]
    ESC --> SL
    PAY -- spans + attestations --> LED[(Provenance Ledger)]
    PAY -. dispute / reversal .-> HITL[HITL Bus]
```

The Payments service never mints authority — it **consumes** the spend caveat already inside the agent's Biscuit token (Identity spec §A.3.3) and enforces cumulative spend via the PDP.

---

# Part A — Money Model & Rails

## A.1 Money representation

> [!WARNING]
> **Never represent money as a float.** All amounts are **integer minor units** (cents, or the currency's smallest unit) plus an ISO-4217 code. Cross-currency is out of scope for v1 — a transaction has exactly one currency end to end; FX happens outside the ledger and enters as a settled amount.

```protobuf
syntax = "proto3";
package aip.payments.v1;
import "google/protobuf/timestamp.proto";

message Money { int64 minor_units = 1; string currency = 2; }   // {120, "USD"} = $1.20

enum Rail { PREPAID = 0; STABLECOIN = 1; CARD = 2; ACH = 3; }

message Account {
  string account_id   = 1;   // ledger account, 1:1 with an agent or org
  string owner_did    = 2;   // did:aip agent OR did:web org
  AccountType type    = 3;   // AGENT_WALLET | ORG_FLOAT | ESCROW | FEE | EXTERNAL
  Money available     = 4;   // spendable now
  Money held          = 5;   // reserved by open holds/escrows
  string residency    = 6;   // region for regulatory routing
}
enum AccountType { AGENT_WALLET = 0; ORG_FLOAT = 1; ESCROW = 2; FEE = 3; EXTERNAL = 4; }
```

## A.2 Rail selection

| Rail | Use case | Settlement | Reversibility |
|---|---|---|---|
| **PREPAID** | Intra-platform micro tool calls | Instant, off-ledger netting | Reversible (internal) |
| **STABLECOIN / L2** | Cross-org, programmable escrow, micro-payments | Seconds, on-chain proof | Escrow-gated |
| **CARD (virtual)** | Legacy merchant purchases | Card-network latency | Chargeback window |
| **ACH / wire** | High-value settlement | Batch (hours–days) | Hard to reverse → HITL required |

Rail choice is a policy decision: the Payments service picks the cheapest rail that satisfies `(amount, counterparty, reversibility_requirement, residency)`. Micro-payments **MUST** prefer PREPAID/STABLECOIN; ACH/wire **MUST** be treated as `IRREVERSIBLE` side-effect class.

---

# Part B — Spend-Caveat Enforcement

Authority to spend lives in the Biscuit token as a Datalog caveat (Identity spec §A.3.3). The Payments service + PDP enforce it against **cumulative** spend, not just per-call.

## B.1 The caveat (recap) and the ambient facts checked against it

```prolog
// carried in the agent's attenuated Biscuit:
check if spend_cents($c), $c <= 500;                 // per-call cap
check if window_spend_cents($w), $w <= 5000;         // rolling-window cap
check if time($t), $t < 2026-08-10T12:05:00Z;        // TTL
```

At charge time the PDP supplies the ambient facts from authoritative counters:

```
spend_cents(120)                 // this transaction
window_spend_cents(4310)         // cumulative in the current window (from ledger)
time(now)
```

All caveat checks must hold — a charge that would push `window_spend_cents` over the cap is denied **before** any rail is touched.

## B.2 Two-phase charge: Authorize (hold) then Capture

To make spend caps race-free under concurrency, spending is **two-phase**:

```mermaid
sequenceDiagram
    participant O as Orchestrator
    participant P as Payments
    participant PDP as PDP
    participant SL as Settlement Ledger
    O->>P: Authorize(amount, idem_key, biscuit)
    P->>PDP: CheckBudget(agent, amount)  // atomic reserve against window cap
    alt within caps
        PDP-->>P: OK, reserved
        P->>SL: post HOLD entry (available-=amt, held+=amt)
        P-->>O: AuthHandle{hold_id, expires}
        O->>P: Capture(hold_id, final<=reserved, idem_key)
        P->>SL: settle: held-=final, counterparty+=final (double-entry)
        P->>SL: release remainder: held-=(reserved-final), available+=(reserved-final)
        P->>PDP: ReleaseReservation(reserved-final)  // return unused window budget
        P-->>O: Charged{settlement_id}
    else over cap
        PDP-->>P: DENY (AIP-PAY-403-SPEND)
        P-->>O: error
    end
```

- **`CheckBudget` is an atomic compare-and-reserve** against the window counter (linearizable KV). Concurrent authorizations cannot collectively exceed the cap — each reserves before proceeding.
- **Holds expire** (default TTL) and auto-release the reservation if never captured, so a crashed run never permanently locks budget.
- **Capture amount ≤ authorized amount** (supports "auth $50, capture $37"). A **partial capture atomically releases the remainder**: the unused `reserved − final` is moved `held → available` *and* its window-budget reservation is returned to the PDP in the same committed transaction as the settlement. The hold is then closed, so the expiry path never double-releases it. (Auth $50 → capture $37 → $13 immediately unlocked and re-spendable.)

```protobuf
service Payments {
  rpc Authorize(AuthorizeRequest) returns (AuthHandle);   // reserve, no money moves yet
  rpc Capture(CaptureRequest) returns (Charge);           // settle the hold
  rpc Void(VoidRequest) returns (VoidAck);                // release an uncaptured hold
  rpc Refund(RefundRequest) returns (Refund);             // reverse a settled charge
  rpc GetTransaction(TxQuery) returns (Transaction);
}

message AuthorizeRequest {
  string agent_did = 1;
  Money amount = 2;
  string counterparty_account = 3;
  string idempotency_key = 4;    // REQUIRED
  string biscuit = 5;            // spend caveat source
  bool   irreversible = 6;       // true -> requires HITL before Capture
  string trace_id = 7;
}
message AuthHandle { string hold_id = 1; Money reserved = 2; google.protobuf.Timestamp expires = 3; }
```

## B.3 Idempotency (exactly-once)

Every mutating call carries an `idempotency_key`. The service stores `(idem_key) -> result` for a retention window; a replay returns the **stored result** without moving money again. This is what makes a fallback/retry in the Orchestrator (Identity/Orch spec §B.4) safe on `PAYMENT` steps — the "never blind-retry payment" rule is backstopped here by exactly-once semantics.

---

# Part C — Escrow State Machine

Cross-party payments (agent buys from a tool/seller) run through **escrow**: funds lock, the seller delivers, a delivery proof releases funds. A dispute window protects irreversible purchases.

## C.1 States & transitions

```mermaid
stateDiagram-v2
    [*] --> INIT
    INIT --> LOCKED: fund escrow (held)
    LOCKED --> DELIVERED: seller submits delivery_proof
    LOCKED --> EXPIRED: lock TTL elapsed (no delivery)
    DELIVERED --> RELEASED: buyer accepts OR dispute window closes
    DELIVERED --> DISPUTED: buyer opens dispute in window
    DISPUTED --> RELEASED: resolution favors seller
    DISPUTED --> REFUNDED: resolution favors buyer
    EXPIRED --> REFUNDED: auto-refund buyer
    RELEASED --> [*]
    REFUNDED --> [*]
```

| State | Funds | Who can act | Next |
|---|---|---|---|
| `INIT` | none moved | buyer | fund → `LOCKED` |
| `LOCKED` | held in ESCROW account | seller (deliver), clock (expire) | `DELIVERED` / `EXPIRED` |
| `DELIVERED` | held | buyer (accept/dispute), clock | `RELEASED` / `DISPUTED` |
| `DISPUTED` | held (frozen) | resolver / HITL | `RELEASED` / `REFUNDED` |
| `EXPIRED` | held | system | `REFUNDED` |
| `RELEASED` | → seller | — | terminal |
| `REFUNDED` | → buyer | — | terminal |

## C.2 Delivery proof

The seller's release condition is a **verifiable delivery proof** — not the seller's word.

```protobuf
service Escrow {
  rpc Open(OpenEscrowRequest) returns (EscrowState);       // INIT -> LOCKED
  rpc SubmitDelivery(DeliveryProof) returns (EscrowState); // LOCKED -> DELIVERED
  rpc Accept(AcceptRequest) returns (EscrowState);         // DELIVERED -> RELEASED
  rpc Dispute(DisputeRequest) returns (EscrowState);       // DELIVERED -> DISPUTED
  rpc Resolve(ResolveRequest) returns (EscrowState);       // DISPUTED -> RELEASED|REFUNDED
}

message DeliveryProof {
  string escrow_id = 1;
  ProofType type = 2;             // TOOL_RESULT_HASH | SIGNED_RECEIPT | ORACLE_ATTESTATION
  bytes  proof = 3;               // e.g. sha-256 of the tool output the buyer received
  string producer_did = 4;        // seller/tool DID that signed it
  bytes  signature = 5;
}
enum ProofType { TOOL_RESULT_HASH = 0; SIGNED_RECEIPT = 1; ORACLE_ATTESTATION = 2; }

message OpenEscrowRequest {
  string buyer_account = 1; string seller_account = 2;
  Money amount = 3; uint32 dispute_window_sec = 4;
  bool   irreversible = 5;        // gates auto-release; forces explicit accept/HITL
  string idempotency_key = 6;
}
```

> [!IMPORTANT]
> **The dispute window is the safety net for autonomous purchases.** For a `reversible` buy, `DELIVERED → RELEASED` auto-fires when the window closes (seller gets paid without buyer action). For an `irreversible` buy, auto-release is **disabled** — the buyer (or HITL) MUST explicitly `Accept`, because there is no post-release recovery. This is the escrow-level expression of the platform's "irreversible ⇒ HITL" invariant.

## C.3 Escrow ↔ Saga integration

Escrow steps participate in the Orchestrator saga (Identity/Orch spec §B.5). The compensation for a `LOCKED`/`DELIVERED` escrow is `Refund`/`Dispute`; once `RELEASED` on an irreversible line the saga can only forward-recover. Hence the planner **MUST** order irreversible releases last.

---

# Part D — Cryptographic Settlement Ledger

The settlement ledger is the financial source of truth: **double-entry** (every movement balances) and **Merkle-chained** (tamper-evident), mirroring the provenance ledger's integrity model.

## D.1 Double-entry invariant

Every transaction is ≥ 2 postings summing to zero per currency. The system-wide invariant `Σ postings == 0` **MUST** hold after every committed transaction; a violation halts settlement and pages an operator.

```protobuf
message LedgerEntry {
  string entry_id     = 1;   // uuidv7
  string tx_id        = 2;   // groups the postings of one transaction
  repeated Posting postings = 3;   // MUST sum to zero per currency
  EntryType type      = 4;   // HOLD | CAPTURE | REFUND | RELEASE | FEE | NETTING
  string idempotency_key = 5;
  Provenance provenance = 6; // trace_id/span_id/authorizing biscuit hash
  google.protobuf.Timestamp ts = 7;
  bytes  merkle_prev  = 8;   // chain link to previous entry's hash
  bytes  entry_hash   = 9;   // H(postings ‖ tx_id ‖ merkle_prev)
  bytes  signature    = 10;  // Ed25519 by the settlement signer key
}
message Posting { string account_id = 1; Money delta = 2; }  // +credit / -debit
message Provenance { string trace_id = 1; string span_id = 2; bytes auth_token_hash = 3; }
```

### Example: capture of a $1.20 tool call with a 15% platform fee

```jsonc
{
  "tx_id": "tx-018f...", "type": "CAPTURE", "idempotency_key": "idem-9a1e...",
  "postings": [
    { "account_id": "escrow:018f",     "delta": { "minor_units": -120, "currency": "USD" } },
    { "account_id": "seller:acme-tool","delta": { "minor_units":  102, "currency": "USD" } },
    { "account_id": "fee:aip",         "delta": { "minor_units":   18, "currency": "USD" } }
  ],                              // sum = 0  ✔ (-120 + 102 + 18)
  "provenance": { "trace_id": "4bf9...", "auth_token_hash": "0x77ab..." }
}
```

## D.2 Chaining, anchoring & verification

```mermaid
flowchart LR
    E1[Entry n-1<br/>hash Hn-1] --> E2[Entry n<br/>Hn = H_postings + Hn-1]
    E2 --> E3[Entry n+1<br/>Hn+1]
    E3 --> ROOT[Periodic Merkle root]
    ROOT --> ANCHOR[External anchor<br/>public chain / notary]
```

- Entries form a hash chain per settlement shard; periodic **Merkle roots** are **anchored externally** (public chain or notary) so no operator — not even the platform — can rewrite settled history undetectably.
- **Verification** of any transaction: recompute `entry_hash`, walk `merkle_prev` to a known-anchored root, verify the signer signature, and confirm `Σ postings == 0`. A counterparty can independently prove they were paid (ARCHITECTURE §1.5).

## D.3 Reconciliation with external rails

Off-platform rails (card, ACH, on-chain) settle asynchronously. Each `EXTERNAL` posting carries a rail reference and starts `PENDING`; a reconciliation job matches rail webhooks/confirmations to entries and flips them `SETTLED`, or raises `AIP-PAY-RECON-MISMATCH` on divergence. The ledger records both the intended and confirmed amounts.

---

# Part E — Reversal, Refund & Chargebacks

| Mechanism | Applies to | Effect |
|---|---|---|
| **Void** | Uncaptured `HOLD` | Release reservation; no money moved |
| **Refund** | Settled `CAPTURE` (reversible rail) | Reverse postings as a new balancing entry (never edit history) |
| **Dispute/Resolve** | Escrow `DELIVERED` | Resolver decides RELEASE vs REFUND |
| **Chargeback** | Card rail | External-initiated reversal; recorded, provenance-linked, seller balance clawed back |

> [!WARNING]
> **Reversal is a new compensating entry, never a mutation.** The ledger is append-only: a refund posts an inverse `REFUND` entry referencing the original `tx_id`. History is immutable; the *net* balance reflects the reversal. This preserves the Merkle chain and the audit trail.

---

# Part F — Compliance, Limits & Safety

- **KYC/KYB tiers** gate what an account may do: unverified agents are capped at low micro-limits and PREPAID only; higher-value rails (CARD/ACH) and marketplace *selling* require verified org identity (a KYB Verifiable Credential from Identity spec §A.2).
- **AML/transaction monitoring:** velocity checks, structuring detection, and sanctioned-counterparty screening run as real-time guardrails (PDP hooks); a trip freezes the transaction and escalates to HITL.
- **Default posture:** new agent wallet limits are **$0**. Every spend limit is explicitly granted via caveat, time-boxed, and revocable mid-flight (ARCHITECTURE §1.5 callout).
- **Residency:** transactions route to the rail/ledger shard matching the account `residency`; cross-border movement is a policy-gated event.

## F.1 Error taxonomy

| AIP code | gRPC status | Meaning | Caller action |
|---|---|---|---|
| `AIP-PAY-403-SPEND` | `PERMISSION_DENIED` (7) | Per-call or window spend cap exceeded | HITL for limit increase |
| `AIP-PAY-402-FUNDS` | `FAILED_PRECONDITION` (9) | Insufficient available balance | Top up / reduce amount |
| `AIP-PAY-409-IDEM` | `ALREADY_EXISTS` (6) | Idempotency replay | Use stored result (not an error) |
| `AIP-PAY-403-KYC` | `PERMISSION_DENIED` (7) | Account tier too low for rail/amount | Complete KYC/KYB |
| `AIP-PAY-423-HITL` | `FAILED_PRECONDITION` (9) | Irreversible payment awaiting approval | Await HITL decision |
| `AIP-PAY-410-EXPIRED` | `DEADLINE_EXCEEDED` (4) | Hold/escrow lock expired | Re-authorize |
| `AIP-PAY-451-RESIDENCY` | `FAILED_PRECONDITION` (9) | Cross-border route blocked | Use in-region rail |
| `AIP-PAY-RECON-MISMATCH` | `INTERNAL` (13) | External rail amount ≠ ledger | Freeze + operator review |
| `AIP-PAY-500-IMBALANCE` | `INTERNAL` (13) | Postings ≠ 0 (invariant break) | Halt settlement, page operator |

> [!IMPORTANT]
> **`AIP-PAY-500-IMBALANCE` is the payments equivalent of a saga-stuck event.** If a committed entry's postings do not sum to zero, the ledger's core invariant is violated — settlement **MUST** halt immediately, emit a high-severity provenance span, and page a human. It is never retried or worked around.

## F.2 Service-level objectives

| Path | Target | Notes |
|---|---|---|
| `Authorize` (reserve) | p99 < 40 ms | atomic CheckBudget on linearizable KV |
| `Capture` (settle) | p99 < 60 ms | double-entry post + Merkle append |
| Escrow `Open` | p99 < 80 ms | fund + lock |
| Idempotency replay | p99 < 20 ms | keyed result cache |
| External rail reconciliation | ≤ rail SLA + 5 min | async match to webhooks |
| Ledger verification (per tx) | < 50 ms | recompute + chain walk to anchored root |

---

## Appendix — End-to-end: an agent buys a paid tool call

```mermaid
sequenceDiagram
    participant AG as Buyer Agent
    participant O as Orchestrator
    participant P as Payments
    participant E as Escrow
    participant TS as Seller Tool
    participant SL as Settlement Ledger
    AG->>O: intent (needs paid tool, budget caveat)
    O->>P: Authorize(amount, idem_key, biscuit)
    P->>SL: HOLD (available-=amt, held+=amt)
    O->>E: Open escrow(buyer, seller, amount, window)
    O->>TS: invoke(tool, idem_key)
    TS-->>O: result
    TS->>E: SubmitDelivery(proof = hash(result), signed)
    O->>E: Accept  (reversible: or window auto-closes)
    E->>P: Capture(hold_id)
    P->>SL: settle: escrow-=amt, seller+=net, fee+=cut  (Σ=0)
    SL->>SL: append Merkle entry + anchor
    P-->>O: Charged{settlement_id, receipt}
    O-->>AG: result + verifiable payment receipt
```
