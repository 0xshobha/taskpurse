# TaskPurse

Give a research agent a spending limit. Let it show what it can learn for free before paying for more.

Nightshift, the first agent, answers a specific question. When USDC leaves a Blend pool on Stellar, how much of the change can we explain from the ledger? In Fixed V2 ledger [65,934,719](https://stellar.expert/explorer/public/ledger/65934719), fifteen withdrawals came from a single position. Counting recipients would be a poor way to estimate how many lenders left. Follow the next 16 ledgers. The same position accounted for 34 of 35 withdrawals, totaling 666,447.4288301 USDC. [The remaining withdrawal](https://horizon.stellar.org/transactions/90d5f8c0c0eeb3152d8fe123ef23fbb40758ccc69180b0c92c35e200627849cb/effects?limit=200) was just 0.09 USDC.

## Try it locally

Use Linux or WSL, Bash 5, Docker Compose v2, Node 22, pnpm 10, uv with Python 3.13 and curl. Public data requires internet access. No wallet, API key or account is required.

```sh
./demo
```

The launcher installs locked packages, starts a private PostgreSQL instance, applies the schema, builds the site and starts both servers on loopback. Use Ctrl+C to stop the servers. Run `docker compose stop db` to stop PostgreSQL while keeping its volume. The local database trusts connections through the project’s private Unix socket. Keep the checkout private to your OS user.

1. Open [Nightshift](http://127.0.0.1:3032/research). The first answer should show a 1,420,392.1990158 USDC drop and 15 withdrawals from one position. Click **Follow this position** and **Save research brief** for the breakdown and links to all 35 follow-up withdrawals. In the separate [YieldBlox case](http://127.0.0.1:3032/research?case=repeat), click **Follow this position**. Expect another [1.0804561 USDC withdrawal](https://horizon.stellar.org/transactions/ba4547d022cfb15a41e419998e9b099ac362933bda8355f7281548d9352353a1/effects?limit=200) in ledger 65,943,651. Choose **Export timeline** to check the position across all three pages. You can also read a custom range of up to eight ledgers. The end is exclusive. An unavailable source leaves the answer unresolved.
2. [Compare two research jobs](http://127.0.0.1:3032/#budget). Compare the defaults, then give YieldBlox first priority and compare again. With the default 1.30 on Stellar and 0.10 on Base, the first job needs 0.50 from Stellar plus the current forwarding fee. If the fee fits the 0.06 cap, both jobs fit with the reserve set to zero. Protect 0.40 and only the first fits. Estimates use a live Circle sandbox quote when forwarding is needed. Last preview uses this browser’s cookie.
3. Optionally, [check a recent transfer](http://127.0.0.1:3032/verify) with a public Stellar Testnet CCTP burn hash for Base Sepolia. A match requires a finalized mint. The RPC must still retain the source transaction. One external example checked on December 14, 2026 went from [Stellar Testnet](https://horizon-testnet.stellar.org/transactions/73c3f64e9581fac7cf7539d89866ac2d1f3611932242585f85a6e0bf18282233) to [Base Sepolia](https://sepolia.basescan.org/tx/0x83d46ed3ee676716715cc410e26b18ce4ecb5849cceb3a82a4004db61ba0369e). Copy `73c3f64e9581fac7cf7539d89866ac2d1f3611932242585f85a6e0bf18282233` to replay the read while history is available. This transfer was unrelated to TaskPurse.
4. Open [Verify](http://127.0.0.1:3032/verify) and press **Check treasury**. Compare the code hash, gross spending, reserve rule and actual USDC balance. This check is independent of the sample transfer.
5. Open the [developer guide](http://127.0.0.1:3032/developers) or the [OpenAPI document](http://127.0.0.1:3032/api/openapi.json).

## Connect a research agent

An MCP client can run [Nightshift](api/taskpurse_mcp.py) directly with Python 3.13 and uv. The two tools read public records from the Stellar archive and Horizon. They run over local stdio with no database, site, API key, wallet or payment service. Replace the path with the absolute path to this checkout’s `api` directory. Use `uv` as the command and the remaining words as individual arguments. Allow up to two minutes for public reads.

```sh
uv --directory /absolute/path/to/taskpurse/api run --frozen --isolated --group agent python -m taskpurse_mcp
```

Ask your agent to check YieldBlox from 65,943,628 for eight ledgers, then follow the original withdrawal position for 24 more. Require the first repeat ledger, amount, source link and content hash.

- `taskpurse_check_pool` takes `pool` (fixed or yieldblox), `start` and `count` (1–8). An unexplained transaction prevents confident attribution.
- `taskpurse_follow_position` also takes `follow` (1–32). It requires a single baseline withdrawal position. It reports gross withdrawals after that baseline. The result includes a reproducible SHA-256 of the full timeline with only local read times excluded.

The direct client can reconstruct the research for free. A saved order and authenticated redelivery belong to the separate operator workflow.

## What runs

```mermaid
flowchart LR
    Browser --> Next[Next.js]
    Next --> API[FastAPI]
    API --> Research[Pool accounting]
    Research --> Sources[Stellar archive and Horizon]
    API --> Preview[Budget preview]
    Preview --> Fees[Circle sandbox]
    Preview --> DB[(PostgreSQL)]
    API --> Verify[Transfer checker]
    Verify --> Records[Stellar Testnet, Circle Iris, Base Sepolia]
    API --> Treasury[Deployment verifier]
    Treasury --> Stellar[Stellar Testnet RPC and Horizon]
```

The research engine is deterministic. It compares contract events with the pool’s USDC balance changes, preserves seven decimal places and flags unexplained movements. Accounting for pool cash does not establish the motive for a transfer. Public results can be cached in memory for 15 minutes.

The browser cannot sign or send funds. Preview balances and task prices are user inputs. There is no spending worker for previews. The separate [Soroban treasury](treasury/src/lib.rs) enforces a fixed recipient, limits, a floor, expiration and revocation. Its local tests use a stand-in messenger. The transfer checker reads public transactions independently of that contract. The [operator guide](docs/operator.md) covers the separate first-party seller, unsigned preflight and opt-in testnet flow.

## Stellar Testnet deployment

The [fixed treasury](https://stellar.expert/explorer/testnet/contract/CBJTRQ6FEFLZGJA5ORV5QEJLZD4TG5W7ZAXHGYISEMAX2UG5LAYL5CZG) was [created in ledger 6,249,083](https://horizon-testnet.stellar.org/transactions/f57d077d8c7f01dc4d85ff254f5ded5c473bd17a40abae425ab0c9955055e142). Its mandate ends December 14, 2026 at 19:23:52 UTC. An expired mandate prevents new dispatch. Testnet resets and history retention may eventually remove records.

- Contract `CBJTRQ6FEFLZGJA5ORV5QEJLZD4TG5W7ZAXHGYISEMAX2UG5LAYL5CZG`
- Wasm SHA-256 `3beb841e82fe9292b2e3df82d06fb6aa87f4d5191ae4487999cdafc9e27b830a`
- The [public check](http://127.0.0.1:3032/api/v1/treasury) recomputes the deployment transaction and address, compares its constructor and code to the live contract, and reads the token balance and messenger allowance. A deployment alone establishes no purchase.

## Treasury controls

Run `./treasury/build` with Stellar CLI 30 on your PATH. It builds the two optimized artifacts in separate directories, then runs the native and compiled contract tests.

- **Fixed** uses the original allowance. The operator trial uses this variant.
- **Hybrid** starts at zero. To raise the spending ceiling, a client must provide both a user-verified WebAuthn P-256 assertion and an independent ML-DSA-65 signature. The contract checks the same challenge for both. It binds the Stellar network, contract, policy version, old and new ceilings, and deadline. The original allowance remains an absolute cap.

The [hybrid checks](treasury/src/hybrid.rs) protect raises only. The original owner can still stop the agent and reclaim funds to the owner address. The factors are fixed at deployment. This version accepts a 37-byte authenticator response without extensions and requires a same-origin assertion. The tests use software signatures. A hardware passkey and a live hybrid deployment have not been verified. See [Stellar’s quantum readiness guide](https://developers.stellar.org/docs/build/quantum-readiness).

## Check the work

Run from the project root. Database checks require the local database. Browser checks require the running site and public data providers.

```sh
(cd api && uv run ruff check . && uv run mypy taskpurse && uv run pytest -q)
(cd api && TEST_POSTGRES=1 PUBLIC_READS=1 uv run pytest -q)
(cd api && PUBLIC_READS=1 uv run --frozen --isolated --group agent pytest -q tests/test_mcp.py)
(cd web && pnpm lint && pnpm check && pnpm exec playwright install chromium && pnpm test)
(cd treasury && cargo fmt --check && cargo clippy --locked --all-targets -- -D warnings && cargo test --locked)
./treasury/build
```

Set `REFERENCE_BURN` to a retained 64-character Stellar Testnet burn hash to include the external transfer checks. Set `WEBGL=1` for the extra Chromium rendering check. The contract build uses Stellar CLI 30 and the Rust `wasm32v1-none` target. For a different host set `TASKPURSE_ORIGIN` and `TASKPURSE_API` before building the web app. The local launcher assumes the default loopback addresses.

## Dependencies

See [pnpm](web/pnpm-lock.yaml), [uv](api/uv.lock) and [Cargo](treasury/Cargo.lock) for exact versions. React, Next.js, Motion, Three.js, FastAPI, Pydantic, the MCP Python SDK and the Ethereum account libraries use MIT licenses. HTTPX and Uvicorn use BSD-3-Clause, Psycopg LGPL-3.0-only, and the Stellar and Soroban SDKs Apache-2.0. Archivo and IBM Plex Mono use OFL-1.1. Lucide uses ISC. GSAP has its own [standard license](https://gsap.com/standard-license/).
