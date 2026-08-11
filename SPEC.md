# SPEC — NFT Mint & Marketplace dApp

This is the contract. It describes exactly one thing to build. `BUILD_PLAN.md`
sequences it; `CLAUDE.md` governs how it's built. Where the plan and this spec
disagree, this spec wins and the conflict is flagged.

A **Locked decision** does not change without an explicit human decision to
change it (Red tier in `CLAUDE.md`). Everything else is fixed unless a milestone
explicitly reopens it.

---

## 1. What we're building

A minimal but real NFT platform on the **Base Sepolia** testnet:

- A creator deploys an **ERC-721 collection** through a factory (gas-cheap
  minimal-proxy clones).
- A creator **mints** tokens into their collection; each token's media is
  uploaded to us, processed, and **pinned to IPFS**, and its metadata JSON is
  pinned too. `tokenURI` is `ipfs://<cid>`.
- A holder **lists** a token for a fixed price on an escrowless
  **Marketplace** contract; a buyer **fills** the listing, ETH goes to the
  seller minus a protocol fee, and the token transfers.
- An **indexer** reads chain events into Postgres, **surviving reorgs**.
- An **API** serves the indexed state; a **web app** browses collections and
  tokens and safely renders the untrusted metadata.

Non-goals (explicitly out of scope): auctions, offers/bids, royalties
enforcement beyond ERC-2981 signaling, multi-chain, fiat on-ramp, mainnet.

---

## 2. Locked decisions

| # | Decision | Value |
|---|----------|-------|
| L1 | Chain / network | Base Sepolia, chainId **84532** |
| L2 | Token standard | ERC-721 (per-collection), ERC-2981 royalty signal |
| L3 | Collection deploy | EIP-1167 minimal proxy via `CollectionFactory` |
| L4 | Marketplace model | Escrowless, approval-based, fixed price, ETH only |
| L5 | Solidity toolchain | Foundry, Solidity **0.8.24**, OpenZeppelin 5.x |
| L6 | Backend runtime | Node.js **20 LTS**, TypeScript **5.x**, ESM |
| L7 | API framework | Fastify 4.x |
| L8 | Chain client (TS) | viem 2.x (indexer + api); wagmi 2.x (web) |
| L9 | Database | PostgreSQL **16** |
| L10 | Migrations | Plain SQL files run by `node-pg-migrate` |
| L11 | Query layer | `pg` (node-postgres) with hand-written SQL; no ORM |
| L12 | Web framework | Next.js **14** (App Router), React 18 |
| L13 | HTML sanitization | `isomorphic-dompurify` at every render boundary |
| L14 | IPFS pinning | Pinata pinning API; reads via configurable gateway |
| L15 | Media processing | `sharp` (images); accept PNG/JPEG/WEBP/GIF only |
| L16 | Monorepo | pnpm workspaces + Turborepo |
| L17 | Package manager | pnpm **9.x** |
| L18 | Test runner (TS) | Vitest |
| L19 | Local chain (tests) | Anvil (from Foundry) |
| L20 | Money units | All on-chain amounts are wei (`bigint`); never float |

---

## 3. Monorepo layout

```
.
├── package.json                # workspace root, scripts, turbo pipeline
├── pnpm-workspace.yaml
├── turbo.json
├── docker-compose.yml          # postgres + anvil for local/integration
├── .env.example
├── packages/
│   ├── contracts/              # Foundry project (Solidity)
│   │   ├── foundry.toml
│   │   ├── src/
│   │   │   ├── Collection.sol
│   │   │   ├── CollectionFactory.sol
│   │   │   └── Marketplace.sol
│   │   ├── test/               # forge tests, one file per contract
│   │   └── script/             # deploy scripts (Anvil + Base Sepolia)
│   ├── shared/                 # TS types + ABIs + pure helpers
│   │   └── src/
│   │       ├── abis/           # generated from forge build artifacts
│   │       ├── types.ts        # domain types shared by api/indexer/web
│   │       └── address.ts      # checksum/normalize helpers (tested)
│   ├── indexer/                # viem log indexer → postgres
│   │   └── src/
│   │       ├── index.ts        # entrypoint / run loop
│   │       ├── cursor.ts       # persisted block cursor
│   │       ├── reorg.ts        # reorg detection + rollback
│   │       ├── handlers/       # one decoder per event
│   │       └── db.ts
│   ├── api/                    # fastify read API + media upload
│   │   └── src/
│   │       ├── server.ts
│   │       ├── routes/
│   │       ├── media/          # upload → validate → process → pin
│   │       └── db.ts
│   └── web/                    # next.js app
│       └── src/
│           ├── app/
│           └── lib/render/     # sanitized metadata rendering
└── migrations/                 # SQL migrations (node-pg-migrate)
```

Package names: `@nft/contracts`, `@nft/shared`, `@nft/indexer`, `@nft/api`,
`@nft/web`.

---

## 4. Contracts

Solidity 0.8.24. All monetary values are `uint256` wei. All contracts inherit
OpenZeppelin where noted. Custom errors are used everywhere (no revert strings)
and are the authoritative list of revert conditions.

### 4.1 `Collection` (ERC-721 clone target)

Inherits `ERC721`, `ERC2981`, `Ownable`. Deployed once as an implementation;
each real collection is an EIP-1167 clone `initialize`d by the factory.

```solidity
function initialize(
    address owner_,
    string calldata name_,
    string calldata symbol_,
    string calldata contractURI_,
    uint96 royaltyBps_,
    address royaltyReceiver_
) external;

function mint(address to, string calldata tokenURI_) external returns (uint256 tokenId);
function setTokenURI(uint256 tokenId, string calldata tokenURI_) external;
function setContractURI(string calldata contractURI_) external;
function contractURI() external view returns (string memory);
function tokenURI(uint256 tokenId) public view override returns (string memory);
function totalMinted() external view returns (uint256);
```

Behavior & reverts:

- `initialize` is callable **once** (clones use an initializer guard).
  - `AlreadyInitialized()` if called a second time.
  - `ZeroAddress()` if `owner_` or `royaltyReceiver_` is `address(0)`.
  - `RoyaltyTooHigh()` if `royaltyBps_ > 1000` (10% cap).
- `mint`
  - `NotOwner()` if `msg.sender != owner()`.
  - `EmptyTokenURI()` if `bytes(tokenURI_).length == 0`.
  - Assigns sequential `tokenId` starting at 1; increments `totalMinted`.
  - Emits standard ERC-721 `Transfer(address(0), to, tokenId)`.
- `setTokenURI`
  - `NotOwner()` if caller isn't owner.
  - `NonexistentToken()` if token not minted.
  - Emits `MetadataUpdate(tokenId)` (ERC-4906).
- `setContractURI` — `NotOwner()` if caller isn't owner.
- `tokenURI` — `NonexistentToken()` if token not minted.

### 4.2 `CollectionFactory`

```solidity
constructor(address collectionImplementation_);

function createCollection(
    string calldata name_,
    string calldata symbol_,
    string calldata contractURI_,
    uint96 royaltyBps_,
    address royaltyReceiver_
) external returns (address collection);

function implementation() external view returns (address);
function collectionsOf(address creator) external view returns (address[] memory);

event CollectionCreated(
    address indexed collection,
    address indexed creator,
    string name,
    string symbol
);
```

Reverts:
- `ZeroImplementation()` in constructor if implementation is `address(0)`.
- `createCollection` forwards `Collection.initialize` reverts (e.g.
  `RoyaltyTooHigh`, `ZeroAddress`), with `msg.sender` as the clone owner.
- Emits `CollectionCreated` after successful init.

### 4.3 `Marketplace`

Escrowless. Seller keeps custody and grants approval; on fill, the marketplace
pulls the token via `safeTransferFrom` and forwards ETH. Inherits
`Ownable`, `ReentrancyGuard`, `Pausable`.

```solidity
constructor(address treasury_, uint96 feeBps_);

struct Listing {
    address seller;
    address collection;
    uint256 tokenId;
    uint256 price;      // wei
    bool active;
}

function list(address collection, uint256 tokenId, uint256 price)
    external returns (bytes32 listingId);
function cancel(bytes32 listingId) external;
function fill(bytes32 listingId) external payable nonReentrant;
function updatePrice(bytes32 listingId, uint256 newPrice) external;

function getListing(bytes32 listingId) external view returns (Listing memory);
function setFeeBps(uint96 newFeeBps) external;      // onlyOwner
function setTreasury(address newTreasury) external; // onlyOwner
function pause() external;                          // onlyOwner
function unpause() external;                        // onlyOwner

event Listed(bytes32 indexed listingId, address indexed seller,
    address indexed collection, uint256 tokenId, uint256 price);
event Cancelled(bytes32 indexed listingId);
event PriceUpdated(bytes32 indexed listingId, uint256 newPrice);
event Filled(bytes32 indexed listingId, address indexed buyer,
    uint256 price, uint256 fee);
event FeeChanged(uint96 newFeeBps);
event TreasuryChanged(address newTreasury);
```

`listingId = keccak256(abi.encode(collection, tokenId, seller, nonce))` where
`nonce` is a per-seller incrementing counter (so a re-list after fill/cancel is
a fresh id).

Constants: `MAX_FEE_BPS = 1000` (10%). Fee math: `fee = price * feeBps / 10000`.

Reverts:
- constructor: `ZeroAddress()` if `treasury_ == address(0)`;
  `FeeTooHigh()` if `feeBps_ > MAX_FEE_BPS`.
- `list`
  - `WhenNotPaused` guard: `EnforcedPause()` if paused.
  - `ZeroPrice()` if `price == 0`.
  - `NotTokenOwner()` if `IERC721(collection).ownerOf(tokenId) != msg.sender`.
  - `NotApproved()` if marketplace is neither `getApproved` nor
    `isApprovedForAll` for the token.
  - `AlreadyListed()` if an active listing with the same computed id exists.
- `cancel`
  - `UnknownListing()` if no such id.
  - `NotSeller()` if `msg.sender != listing.seller`.
  - `NotActive()` if already inactive.
- `fill`
  - `EnforcedPause()` if paused.
  - `UnknownListing()` / `NotActive()` as above.
  - `WrongPrice()` if `msg.value != listing.price`.
  - `SellerNoLongerOwner()` if seller no longer owns the token.
  - `SellerRevokedApproval()` if approval was revoked.
  - On success: marks inactive, transfers token buyer←seller, pays
    `price - fee` to seller and `fee` to treasury, emits `Filled`. Any ETH
    transfer failure reverts the whole call (`PayoutFailed()`).
- `updatePrice`
  - `UnknownListing()` / `NotSeller()` / `NotActive()` as above;
    `ZeroPrice()` if `newPrice == 0`.
- `setFeeBps` — `FeeTooHigh()` if `> MAX_FEE_BPS`; `OwnableUnauthorizedAccount`
  if not owner.
- `setTreasury` — `ZeroAddress()`; owner-gated.

Reentrancy: `fill` is `nonReentrant` and follows checks-effects-interactions
(listing marked inactive before any external call).

---

## 5. Database (PostgreSQL 16)

Full DDL. Addresses are stored lowercase `0x`-prefixed `citext`/`text`
(checksum is a presentation concern). Amounts are `numeric(78,0)` to hold
`uint256` exactly. All timestamps are `timestamptz`. Every table has an
indexer-provenance stamp (`block_number`, `log_index`) where it reflects a chain
event, so reorg rollback is a simple delete-above-cursor.

```sql
-- 001_init.sql

CREATE EXTENSION IF NOT EXISTS citext;

-- Single-row indexer position. Reorg-safe: last_finalized never rolls back.
CREATE TABLE indexer_cursor (
    id                smallint    PRIMARY KEY DEFAULT 1 CHECK (id = 1),
    last_block        bigint      NOT NULL,          -- highest block processed
    last_block_hash   text        NOT NULL,          -- for reorg detection
    last_finalized    bigint      NOT NULL DEFAULT 0,-- below this, immutable
    updated_at        timestamptz NOT NULL DEFAULT now()
);

-- Ring buffer of recent block hashes for reorg detection.
CREATE TABLE seen_blocks (
    block_number  bigint PRIMARY KEY,
    block_hash    text   NOT NULL,
    parent_hash   text   NOT NULL,
    inserted_at   timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE collections (
    address        citext      PRIMARY KEY,
    creator        citext      NOT NULL,
    name           text        NOT NULL,
    symbol         text        NOT NULL,
    contract_uri   text,
    royalty_bps    integer     NOT NULL DEFAULT 0,
    royalty_receiver citext,
    total_minted   bigint      NOT NULL DEFAULT 0,
    block_number   bigint      NOT NULL,
    log_index      integer     NOT NULL,
    created_at     timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX collections_creator_idx ON collections (creator);

CREATE TABLE tokens (
    collection     citext      NOT NULL REFERENCES collections(address),
    token_id       numeric(78,0) NOT NULL,
    owner          citext      NOT NULL,
    token_uri      text,
    -- resolved metadata; NULL until the resolver fetches + validates it
    metadata_name  text,
    metadata_description text,
    metadata_image_cid text,
    metadata_status text NOT NULL DEFAULT 'unresolved'
        CHECK (metadata_status IN ('unresolved','resolved','invalid')),
    block_number   bigint      NOT NULL,   -- last mutating event
    log_index      integer     NOT NULL,
    created_at     timestamptz NOT NULL DEFAULT now(),
    updated_at     timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (collection, token_id)
);
CREATE INDEX tokens_owner_idx ON tokens (owner);

CREATE TABLE transfers (
    id             bigserial   PRIMARY KEY,
    collection     citext      NOT NULL,
    token_id       numeric(78,0) NOT NULL,
    from_addr      citext      NOT NULL,
    to_addr        citext      NOT NULL,
    tx_hash        text        NOT NULL,
    block_number   bigint      NOT NULL,
    log_index      integer     NOT NULL,
    UNIQUE (block_number, log_index)
);
CREATE INDEX transfers_token_idx ON transfers (collection, token_id);

CREATE TABLE listings (
    listing_id     text        PRIMARY KEY,   -- bytes32 hex
    seller         citext      NOT NULL,
    collection     citext      NOT NULL,
    token_id       numeric(78,0) NOT NULL,
    price          numeric(78,0) NOT NULL,
    status         text        NOT NULL DEFAULT 'active'
        CHECK (status IN ('active','cancelled','filled')),
    block_number   bigint      NOT NULL,
    log_index      integer     NOT NULL,
    created_at     timestamptz NOT NULL DEFAULT now(),
    updated_at     timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX listings_active_idx ON listings (status) WHERE status = 'active';
CREATE INDEX listings_token_idx ON listings (collection, token_id);

CREATE TABLE sales (
    id             bigserial   PRIMARY KEY,
    listing_id     text        NOT NULL,
    buyer          citext      NOT NULL,
    seller         citext      NOT NULL,
    collection     citext      NOT NULL,
    token_id       numeric(78,0) NOT NULL,
    price          numeric(78,0) NOT NULL,
    fee            numeric(78,0) NOT NULL,
    tx_hash        text        NOT NULL,
    block_number   bigint      NOT NULL,
    log_index      integer     NOT NULL,
    UNIQUE (block_number, log_index)
);

-- Media pipeline state (see §7). Not a chain projection.
CREATE TABLE media_assets (
    id             uuid        PRIMARY KEY DEFAULT gen_random_uuid(),
    sha256         text        NOT NULL UNIQUE,   -- content-addressed dedupe
    mime           text        NOT NULL,
    bytes          bigint      NOT NULL,
    width          integer,
    height         integer,
    image_cid      text,                          -- pinned original
    thumb_cid      text,                          -- pinned 512px thumb
    metadata_cid   text,                          -- pinned metadata json
    status         text        NOT NULL DEFAULT 'received'
        CHECK (status IN ('received','processing','pinned','failed')),
    error          text,
    created_at     timestamptz NOT NULL DEFAULT now(),
    updated_at     timestamptz NOT NULL DEFAULT now()
);
```

Rollback contract: on reorg to block `N`, the indexer deletes every row in the
chain-projection tables (`transfers`, `sales`, and event-derived rows of
`collections`/`tokens`/`listings`) with `block_number > N`, then re-derives
current `tokens.owner` / `listings.status` by replaying from the surviving rows.
`media_assets` is never touched by reorgs.

---

## 6. API (Fastify)

Base path `/v1`. JSON only. Reads come from Postgres (never live-chain on the
request path). All list endpoints are keyset-paginated (`?cursor=&limit=` with
`limit` ≤ 100, default 25). Untrusted text is returned **verbatim** in JSON
(escaping is the client's job at render); the API sets
`X-Content-Type-Options: nosniff` and never serves untrusted content as HTML.

| Method | Path | Purpose | Key rejections |
|--------|------|---------|----------------|
| GET | `/v1/health` | liveness + indexer lag | — |
| GET | `/v1/collections` | list collections (keyset) | 400 bad cursor/limit |
| GET | `/v1/collections/:address` | one collection | 400 bad addr, 404 unknown |
| GET | `/v1/collections/:address/tokens` | tokens in a collection | 400/404 |
| GET | `/v1/tokens/:address/:tokenId` | one token + resolved metadata | 400/404 |
| GET | `/v1/tokens/:address/:tokenId/history` | transfers + sales | 400/404 |
| GET | `/v1/listings` | active listings (filter `?collection=`) | 400 |
| GET | `/v1/owners/:address/tokens` | tokens held by a wallet | 400 bad addr |
| POST | `/v1/media` | upload image → validate/process/pin | 400/413/415/422 |
| GET | `/v1/media/:id` | media asset status + CIDs | 404 |

`POST /v1/media` contract:
- `multipart/form-data`, single field `file`.
- **415** if MIME ∉ {png, jpeg, webp, gif} (sniffed from bytes, not the
  header).
- **413** if bytes > `MEDIA_MAX_BYTES`.
- **422** if the bytes don't decode as a valid image.
- On success **201** `{ id, sha256, status }`; processing/pinning is async, poll
  `GET /v1/media/:id` for `image_cid`/`thumb_cid`/`metadata_cid`.
- Dedupe by sha256: re-uploading identical bytes returns the existing asset.

Every route validates params with a schema (address = `^0x[0-9a-fA-F]{40}$`,
tokenId = decimal string fitting uint256) before touching the DB. Address
inputs are lowercased before lookup. No route ever reflects request input into
an HTML response.

---

## 7. Media & IPFS pipeline

Upload path, all server-side, all treating bytes as hostile:

1. **Receive** (`POST /v1/media`) — stream to a temp file with a hard byte cap
   enforced *during* streaming (not after), so an oversized upload is aborted
   early.
2. **Sniff** — detect the real MIME from magic bytes; reject if not in the
   allowlist (L15). Never trust the client-provided content-type or filename.
3. **Decode & bound** — open with `sharp`; reject if dimensions exceed
   `MEDIA_MAX_PIXELS` or it fails to decode. Strip all metadata/EXIF on
   re-encode (privacy + removes embedded payloads).
4. **Hash** — sha256 the *original* bytes; dedupe against `media_assets`.
5. **Thumbnail** — produce a 512px longest-edge WEBP thumbnail.
6. **Pin** — pin original + thumbnail to IPFS via Pinata; get CIDs.
7. **Metadata JSON** — build the ERC-721 metadata document
   `{ name, description, image: "ipfs://<imageCid>", attributes }`, with
   `name`/`description` taken from the request (stored verbatim, never executed)
   and pin it too → `metadata_cid`. That CID is what `mint`'s `tokenURI`
   becomes (`ipfs://<metadata_cid>`).
8. **Record** — update `media_assets` to `pinned` with all three CIDs.

Read path: the API/web resolve `ipfs://<cid>` through `IPFS_GATEWAY_URL` only,
with a timeout and size cap; a fetch that fails or exceeds the cap marks the
token `metadata_status = 'invalid'` and renders a placeholder — it never blocks
or crashes a request. Server-side resolution refuses non-ipfs, `file://`,
internal, and link-local targets (SSRF guard, per `CLAUDE.md` §5).

---

## 8. Indexer semantics

Single forward run-loop over Base Sepolia logs, using viem. It is the only
writer of chain-projection tables.

**Confirmations & finality.** `CONFIRMATIONS` (default 5) blocks are considered
reorg-risky; below `head - CONFIRMATIONS` a block is treated as final and its
hash is recorded as `last_finalized`. The indexer only advances `last_finalized`
monotonically.

**Per-tick loop:**
1. Read `head = eth_blockNumber`.
2. `toBlock = head` (we index unfinalized blocks too, for freshness, but see
   reorg handling).
3. Fetch logs for our contract addresses from `last_block + 1` to `toBlock` in
   ranges ≤ `LOG_RANGE` (default 2000) blocks.
4. For each block in the range, verify `parentHash` chains onto the previously
   seen block hash. If it doesn't → **reorg** (below).
5. Decode logs (see event map) and apply within a single DB transaction per
   batch; write `seen_blocks` and advance `indexer_cursor`.

**Reorg handling:**
- Detection: the new block's `parentHash` ≠ the stored hash for its parent, or
  a block we already stored now reports a different hash.
- Rollback: find the highest block `N` where our stored hash still matches the
  chain. Delete all chain-projection rows with `block_number > N`
  (per §5 rollback contract), truncate `seen_blocks` above `N`, set
  `indexer_cursor.last_block = N`. Never roll back below `last_finalized`; if a
  reorg claims to go deeper than finality, that's a fatal invariant violation —
  stop and alert, do not corrupt state.
- Re-index: resume forward from `N + 1`.

**Idempotency:** every apply is keyed on `(block_number, log_index)` with a
unique constraint; re-processing the same log is a no-op (ON CONFLICT DO
NOTHING for append tables; deterministic upsert for state tables).

**Event map:**

| Contract | Event | Effect |
|----------|-------|--------|
| Factory | `CollectionCreated` | upsert `collections` row |
| Collection | `Transfer` | insert `transfers`; upsert `tokens.owner`; on mint (`from=0`) create token + bump `total_minted` |
| Collection | `MetadataUpdate` | mark token metadata `unresolved` to re-resolve |
| Marketplace | `Listed` | insert `listings` (active) |
| Marketplace | `Cancelled` | set listing `cancelled` |
| Marketplace | `PriceUpdated` | update listing price |
| Marketplace | `Filled` | set listing `filled`; insert `sales` |

Collection contracts are discovered dynamically: when a `CollectionCreated` is
seen, that clone address is added to the watched set from its creation block
onward.

A separate **metadata resolver** worker (not the log loop) picks `tokens` with
`metadata_status='unresolved'`, resolves `token_uri` per §7 read-path rules, and
fills `metadata_*` fields or marks `invalid`.

---

## 9. Web app

Next.js App Router. Server components read the API. Pages: collections index,
collection detail, token detail (with metadata + history), wallet page, and a
create/mint flow (wallet-connected via wagmi, writing to the contracts).

**The one rule that matters most here:** every field that originated off-chain
or from a stranger — collection name, token name/description, attribute
key/values, external URLs — is rendered through the sanitizer (L13). No
`dangerouslySetInnerHTML` from any such field, ever. Attribute values render as
plain text. Any URL from metadata is validated (`https:`/`ipfs:` only) before
becoming an `href`, and gets `rel="noopener noreferrer nofollow"`. There is a
test that proves a token whose name is `<img src=x onerror=alert(1)>` renders
inert.

---

## 10. Configuration

All config comes from environment variables listed in `.env.example`. The app
validates them at startup with a schema and refuses to boot on a missing/invalid
required var (fail fast, don't half-run). Secrets never have defaults in code.
See `.env.example` for the full list and which are required per package.
