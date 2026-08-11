# BUILD PLAN — M0 → M13

Execute one milestone per turn, in order, under `PROMPT.md`'s loop and
`CLAUDE.md`'s gates. Each milestone has a literal **Verify:** command whose real
output you must paste, and a **Done when:** checklist you must satisfy against
that output. A milestone that references `SPEC.md` means the section it names is
the acceptance authority.

Assumptions the harness provides (set up in M0): `docker compose up -d` gives a
local Postgres and an Anvil node; `pnpm` is installed; Foundry (`forge`,
`anvil`, `cast`) is on PATH. Integration milestones start these ephemerally.

---

## M0 — Repo bootstrap

Stand up the monorepo skeleton per `SPEC.md` §3: pnpm workspace root,
`turbo.json`, `docker-compose.yml` (postgres 16 + anvil), the five empty
workspace packages with their `package.json`, TypeScript base config, Prettier,
ESLint, and the seven root scripts (`format:check`, `lint`, `typecheck`,
`test:unit`, `test:integration`, `build`, plus `test`) wired through Turbo.
Copy `.env.example` to `.env` is a developer step — do not commit `.env`.

**Verify:** `pnpm install && pnpm -w run typecheck && pnpm format:check && docker compose config -q && echo OK`

**Done when:**
- `pnpm install` completes and all five packages resolve in the workspace.
- `pnpm typecheck` passes on the empty skeleton (no errors).
- `pnpm format:check` passes.
- `docker compose config -q` validates (postgres + anvil services present).
- `.gitignore` excludes `.env`, `node_modules`, `dist`, `out`, `cache`,
  `broadcast`.

---

## M1 — Shared types & address helpers

Build `@nft/shared`: the domain `types.ts` from `SPEC.md` (§5/§6 shapes),
`address.ts` with `normalizeAddress`/`isAddress`/`toChecksum` (tested), and an
`abis/` placeholder. Pure, no I/O.

**Verify:** `pnpm --filter @nft/shared test:unit && pnpm --filter @nft/shared typecheck`

**Done when:**
- `normalizeAddress` lowercases + validates; rejects non-addresses with a typed
  error; tests cover valid, mixed-case, too-short, non-hex.
- `toChecksum` round-trips against known EIP-55 vectors.
- Coverage for `@nft/shared` ≥ 90% (paste the coverage summary line).

---

## M2 — Contracts: Collection + Factory

Implement `Collection.sol` and `CollectionFactory.sol` per `SPEC.md` §4.1–4.2,
including every custom error. Foundry tests cover each function's happy path and
**every** documented revert. Wire `forge fmt` and `forge build` into the root
`format:check`/`build` gates.

**Verify:** `forge test --root packages/contracts -vvv && forge coverage --root packages/contracts`

**Done when:**
- Every custom error in §4.1–4.2 has a test that triggers it.
- Clone `initialize` cannot be called twice; factory sets clone owner to
  `msg.sender`; `CollectionCreated` emitted with correct args.
- `forge coverage` line coverage for `src/Collection.sol` + `src/CollectionFactory.sol` ≥ 95% (paste the table).

---

## M3 — Contracts: Marketplace

Implement `Marketplace.sol` per `SPEC.md` §4.3: listing id derivation, fee math,
pause, reentrancy guard, and every revert. Include a reentrancy attacker test
and a fee-sweep test.

**Verify:** `forge test --root packages/contracts --match-contract Marketplace -vvv && forge coverage --root packages/contracts --match-contract Marketplace`

**Done when:**
- Each revert in §4.3 (`ZeroPrice`, `NotTokenOwner`, `NotApproved`,
  `AlreadyListed`, `WrongPrice`, `SellerNoLongerOwner`, `SellerRevokedApproval`,
  `NotSeller`, `NotActive`, `UnknownListing`, `FeeTooHigh`, `PayoutFailed`) has a
  test.
- A reentrant `fill` cannot re-enter (state marked inactive before transfer);
  test proves it reverts.
- `fill` pays `price - fee` to seller and `fee` to treasury; asserted with exact
  wei balances.
- Coverage for `src/Marketplace.sol` ≥ 95% (paste the table).

---

## M4 — Migrations & DB layer

Land the SQL migrations from `SPEC.md` §5 (run by node-pg-migrate) and a small
`db` module in `@nft/shared` (or per-package `db.ts`) with a typed query helper.
Integration test runs migrations against the compose Postgres, asserts schema.

**Verify:** `docker compose up -d postgres && pnpm --filter @nft/api run migrate:up && pnpm --filter @nft/api test:integration -t "schema"`

**Done when:**
- All tables from §5 exist with the specified columns, checks, and indexes
  (test introspects `information_schema`).
- `migrate:down` cleanly reverts; re-`up` is idempotent.
- `numeric(78,0)` columns round-trip a max-uint256 value without loss (test).

---

## M5 — Indexer core + cursor

Build the forward run-loop, `cursor.ts`, `db.ts`, and the event decoders for
Factory + Collection `Transfer`/`MetadataUpdate`, per `SPEC.md` §8 (reorg logic
lands in M6). Integration test drives it against Anvil with the M2 contracts
deployed.

**Verify:** `docker compose up -d && pnpm --filter @nft/indexer test:integration -t "indexes mint and transfer"`

**Done when:**
- Deploying a collection + minting on Anvil produces a `collections` row and a
  `tokens` row with the right owner; a subsequent transfer updates `owner` and
  appends a `transfers` row.
- Cursor advances and persists; restarting the indexer resumes from the cursor,
  not from genesis (test kills and restarts).
- Re-processing the same block is a no-op (idempotency test on
  `(block_number, log_index)`).

---

## M6 — Indexer reorg handling

Implement `reorg.ts` and `seen_blocks` per `SPEC.md` §8: parent-hash chaining,
rollback-above-N, finality floor, and the fatal-if-deeper-than-finality
invariant. Test with a simulated fork on Anvil (snapshot/revert).

**Verify:** `pnpm --filter @nft/indexer test:integration -t "reorg"`

**Done when:**
- A fork that orphans a mint removes the orphaned `tokens`/`transfers` rows and
  re-indexes the canonical chain (test asserts final state matches canonical).
- Rollback never deletes below `last_finalized`; a reorg deeper than finality
  throws the fatal invariant error instead of corrupting state (test).
- After reorg, `tokens.owner` and `listings.status` match a fresh full re-index
  of the canonical chain (equivalence test).

---

## M7 — Indexer marketplace events

Add `Listed`/`Cancelled`/`PriceUpdated`/`Filled` decoders → `listings`/`sales`
per `SPEC.md` §8 event map. Dynamic watch-set for collection clones.

**Verify:** `pnpm --filter @nft/indexer test:integration -t "marketplace lifecycle"`

**Done when:**
- List → updatePrice → fill on Anvil yields a `listings` row ending `filled`
  and a `sales` row with correct `price`/`fee`.
- A cancel path yields status `cancelled` and no sale.
- Newly created collection clones are auto-added to the watched set from their
  creation block (test creates a collection mid-run and sees its mint indexed).

---

## M8 — Media pipeline

Implement `POST /v1/media` and the §7 pipeline in `@nft/api`: streaming byte
cap, magic-byte sniff, sharp decode/bound/strip, sha256 dedupe, thumbnail, and a
**mockable** Pinata client (tests use a fake pinner — no real pinning; real
pinning is Red-tier). Metadata JSON assembly included.

**Verify:** `pnpm --filter @nft/api test:integration -t "media"`

**Done when:**
- Valid PNG/JPEG/WEBP/GIF upload → `media_assets` row reaching `pinned` with
  `image_cid`/`thumb_cid`/`metadata_cid` (from the fake pinner).
- Non-image bytes with an image content-type header are rejected **415** (sniff
  beats header); oversize is **413** aborted mid-stream; corrupt image is
  **422**.
- Identical re-upload dedupes to the same `sha256`/asset (test).
- EXIF is stripped from the re-encoded output (test asserts no EXIF).

---

## M9 — API read routes

Implement the remaining `SPEC.md` §6 routes with schema validation, keyset
pagination, `nosniff`, and verbatim-JSON untrusted text. Integration tests seed
Postgres and hit every route.

**Verify:** `pnpm --filter @nft/api test:integration -t "routes" && pnpm --filter @nft/api test:unit`

**Done when:**
- Every route in the §6 table has a happy-path test and a rejected-input test
  (bad address → 400, unknown → 404, oversize limit → 400).
- Pagination is stable under insertion (keyset, not offset) — test proves no
  skips/dupes across pages.
- `/v1/health` reports indexer lag (head vs `last_block`).
- API coverage ≥ 85% (paste summary).

---

## M10 — Metadata resolver

Implement the §8 resolver worker: pick `unresolved` tokens, fetch `token_uri`
through `IPFS_GATEWAY_URL` with timeout/size cap + SSRF guard, populate
`metadata_*` or mark `invalid`.

**Verify:** `pnpm --filter @nft/indexer test:integration -t "resolver"`

**Done when:**
- A token pointing at a valid pinned metadata doc becomes `resolved` with
  name/description/image_cid filled.
- A `file://`, internal-IP, or link-local `token_uri` is refused by the SSRF
  guard and marked `invalid` — never fetched (test asserts no outbound attempt).
- A doc exceeding the size cap or timing out marks `invalid`, doesn't hang
  (test with a slow/large fake).

---

## M11 — Web: safe rendering

Build the web read pages (collections, collection, token, wallet) and the
`lib/render` sanitization layer per `SPEC.md` §9 and `CLAUDE.md` §5.

**Verify:** `pnpm --filter @nft/web test:unit -t "sanitize" && pnpm --filter @nft/web build`

**Done when:**
- A token whose `metadata_name` is `<img src=x onerror=alert(1)>` renders as
  inert text; test asserts no `onerror` attribute and no script execution.
- Metadata URLs that aren't `https:`/`ipfs:` are dropped (not rendered as
  links); allowed links get `rel="noopener noreferrer nofollow"`.
- No `dangerouslySetInnerHTML` fed by any metadata field anywhere (grep-based
  test or lint rule).
- `pnpm --filter @nft/web build` succeeds.

---

## M12 — Web: mint & list flow

Wallet-connected create/mint/list flow with wagmi + viem, writing to the M2/M3
contracts on a local Anvil (Red-tier gate: no Base Sepolia deploy without human
sign-off — tests target Anvil only).

**Verify:** `pnpm --filter @nft/web test:integration -t "mint flow" && pnpm --filter @nft/web typecheck`

**Done when:**
- The upload → mint path calls `POST /v1/media`, then `mint` with
  `ipfs://<metadata_cid>`; test drives it against Anvil + a fake pinner and sees
  the token appear via the indexer/API.
- The list flow requests approval then calls `Marketplace.list`; a filled
  listing shows as sold in the UI (against Anvil).
- Amounts are handled as `bigint` wei end-to-end (no float); typecheck enforces.

---

## M13 — Full stack e2e + release gate

One integration test wiring compose Postgres + Anvil + indexer + api + a headed
web build: deploy contracts, mint, list, fill, and assert the API/web reflect
final state. Then run **all seven gates** from `CLAUDE.md` §2 green.

**Verify:** `pnpm build && pnpm lint && pnpm typecheck && pnpm test:unit && pnpm test:integration && pnpm format:check && pnpm audit --prod`

**Done when:**
- The e2e test passes: on-chain mint→list→fill is visible through the API and
  the rendered web page, with correct owner, price, fee, and status.
- All seven gates are green (paste each command's tail).
- Coverage floors from `CLAUDE.md` §3 are met for contracts/indexer/api/shared
  (paste the numbers).
- No secrets in the diff; `.env` is not tracked (`git ls-files | grep -c '^\.env$'` is `0`).
