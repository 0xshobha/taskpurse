# TaskPurse

Two research jobs compete for one budget. Which one should run, and how do you know it paid the right amount?

TaskPurse lets a research team cap an agent’s USDC spending on Stellar. The treasury enforces the limit and protects a reserve. Nightshift, our research agent, can recover a paid report after a service restart using the original order.

**One testnet order, end to end.** With 1.10 test USDC in the treasury, the first job cost 0.652273 including the forwarding fee. That left 0.447727 on Stellar and kept the 0.40 reserve intact. The second job exceeded the remaining allowance. We ran both the buyer and the seller.

Nightshift followed a Blend YieldBlox position across 32 public Stellar ledgers. After two withdrawals in the first eight, it found [one more for 1.0804561 USDC](https://horizon.stellar.org/transactions/ba4547d022cfb15a41e419998e9b099ac362933bda8355f7281548d9352353a1/effects?limit=200) at ledger 65,943,651. A position can serve many people.

## Check the transfer first

From this checkout, run the public check with [uv](https://docs.astral.sh/uv/) and Python 3.13. It reads Stellar Testnet, Circle and Base Sepolia. No wallet, database, browser or API key is required.

```sh
uv --directory api run --frozen --isolated --no-dev python -m taskpurse.check recorded
```

Look for `status` equal to `confirmed`, an empty `differences` list and a credit of `0.600000`. The job ID comes from checking the dispatch against the recorded Stellar events. This confirms funding. The seller payment and the report each have their own check below.

To try a different expectation, append `--credit-usdc 0.600001`. The same finalized credit should return `exception` with a credit difference of one millionth. Supplying any expectation replaces the example instructions. The command exits with 0 for confirmed credit, 1 for a discrepancy or unsupported operation, 2 for invalid input and 3 for a retryable read.

![The recorded Nightshift transfer. A 0.652273 debit left a 0.60 credit and stayed within the 0.66 limit.](docs/transfer-check.png)

## How to run

Use Linux or WSL, Bash 5, Docker Compose v2, Node 22, pnpm 10, uv with Python 3.13 and curl. Public data requires internet access. You can verify the run without a wallet, account, operator database or API key.

```sh
./demo
```

The launcher installs locked packages, starts PostgreSQL, applies the schema, builds the site and starts both servers on loopback. Open [the recorded run](http://127.0.0.1:3032/run) to reproduce the research and check its payment. For the transfer alone, open [Transfer check](http://127.0.0.1:3032/verify) and choose **Check Nightshift example**. Allow up to two minutes for a cold read. Use Ctrl+C to stop the servers, then `docker compose stop db` to stop PostgreSQL without deleting the volume. The database trusts connections through a private Unix socket. Keep the checkout private to your OS user.

### Hosted demo container

The Dockerfile packages the same website and API with a private PostgreSQL socket for budget previews. Only the web server listens publicly. The image excludes the operator and seller entry points. Do not attach wallets or operator data. Preview history can disappear when the instance sleeps or restarts. Public verification reads the original network records again.

For Docker on your laptop, run these commands from the checkout and open [the replay](http://127.0.0.1:10000/run).

```sh
docker build --build-arg TASKPURSE_ORIGIN=http://127.0.0.1:10000 -t taskpurse-web .
docker run --rm -p 127.0.0.1:10000:10000 taskpurse-web
```

On Render, use the Docker runtime at the repository root. The image takes the public origin from the RENDER_EXTERNAL_URL build argument unless TASKPURSE_ORIGIN overrides it. The web server uses PORT and forwards requests to FastAPI on loopback. Use /api/openapi.json for readiness.

## Follow the money

On December 14, 2026 the operator funded the fixed treasury with 1.10 test USDC. It protected 0.40 and capped total spending at 0.66. The agent prioritized YieldBlox. The Fixed V2 job exceeded the remaining allowance and the planner declined it before a second dispatch.

| Public record | What to check |
| --- | --- |
| [Stellar deposit](https://horizon-testnet.stellar.org/transactions/8f2151bd9c4f14c10cd3df33bb3411e462c3187fdc2ac37e95ea41fae7ed845d) | The owner transferred 1.10 test USDC to the Soroban treasury. |
| [Stellar dispatch](https://horizon-testnet.stellar.org/transactions/d4edaed00f7b72fe576e5f3f6ded637c2def17e625289d8dd2ca8611c8bc5326) | The agent sent 0.652273 and left **0.447727** in the treasury. |
| [Base Sepolia mint](https://sepolia.basescan.org/tx/0x47717776ffd1677974d97e9a67b315c10f4b5c2bedf10716d0c77b58cbdd0720) | Circle CCTP credited 0.60 after a 0.052273 forwarding fee. |
| [Base Sepolia payment](https://sepolia.basescan.org/tx/0x17e2f00da6d9deb2f6191640a840d7774f676511722a962d58670473f7c91d49) | The buyer spent that 0.60 once through x402. Its authorization nonce binds the job, question, parties, network, token, service and price. |

The forwarding fee is part of the 0.652273 debit. The dispatch separately cost 0.0058026 test XLM. The [replay API](http://127.0.0.1:3032/api/v1/run) verifies the signed Stellar operations, checks six contract events against the transaction result and reconciles Circle’s message with the finalized mint and payment. It requires Stellar Testnet history, Circle and Base Sepolia. A missing record leaves verification unresolved.

The operator ran both sides of this test. The research data is public. The service charged for a saved timeline with authenticated retrieval. This is a first-party test of payment and recovery. No outside customer paid for the report.

**Recovery was verified locally.** We restarted the seller with settlement disabled. A fresh buyer process authenticated, retrieved the original order and checked it against all 32 ledgers. The database held one dispatch, one seller order and one matching delivery. Public receipts prove the payment. The [research endpoint](http://127.0.0.1:3032/api/v1/run/research) compares a reconstruction with the locally recorded content hash. Choose **Save public research brief** for the evidence links and exact inputs.

## Reconcile your own transfers

Paste a recent Stellar Testnet burn hash or its Stellar Expert or Horizon transaction URL into [Transfer check](http://127.0.0.1:3032/verify). Only the hash goes to the public providers. Add a recipient, exact credit or maximum debit to compare instructions. The debit includes Circle fees. All amounts use test USDC with up to six decimal places.

- **Batch review** accepts up to ten distinct burns. Paste one per line, or use columns `burn,recipient,credit_usdc,max_debit_usdc` separated by commas or tabs. Leave optional cells empty. A repeated burn stops the batch before any lookup.
- **Retry open rows** rechecks only unresolved reads. A single check can watch a pending transfer for up to three more reads, 30 seconds apart. Stopping, editing the input or leaving the page cancels the watch. No retry signs or sends funds.
- **JSON and CSV** include the checked instructions and credit status. Only confirmed rows count toward totals. A finalized credit can still differ from the instructions. Seller payment and delivery remain separate.

The API accepts the same fields at `POST /api/v1/transfers/check`. Inspect `status` even when HTTP returns 200. Only the recorded dispatch has a saved event proof for when Stellar RPC history expires. It still requires the Horizon transaction, Circle message and finalized Base receipt.

## Try the other paths

- **[Free investigation](http://127.0.0.1:3032/research)**. In Fixed V2, [ledger 65,934,719](https://stellar.expert/explorer/public/ledger/65934719) shows 15 withdrawals from one position. Choose **Follow this position** to trace 16 more ledgers. That position made 34 of 35 withdrawals, totaling 666,447.4288301 USDC. [The other withdrawal](https://horizon.stellar.org/transactions/90d5f8c0c0eeb3152d8fe123ef23fbb40758ccc69180b0c92c35e200627849cb/effects?limit=200) was 0.09 USDC. Choose **Save research brief** for sources.
- **[Budget preview](http://127.0.0.1:3032/#budget)**. This separate example isolates the reserve rule. Start with 1.30 on Stellar, 0.10 on Base and two jobs at 0.60 each. Set the reserve to zero. Both fit if the current forwarding fees stay within the limits. Protect 0.40 and only the first fits. Switch priority to choose which one. A preview cannot move funds.
- **[Live checks](http://127.0.0.1:3032/verify)**. Choose **Check treasury** to inspect the current balance and allowance. You can also check a recent Stellar Testnet burn for Base Sepolia while the RPC retains it. The historical replay works independently of the live contract state.
- **[Developer guide](http://127.0.0.1:3032/developers)** and **[OpenAPI](http://127.0.0.1:3032/api/openapi.json)** describe public requests, units and errors.

## Connect a research agent

To repeat a browser investigation, open [YieldBlox](http://127.0.0.1:3032/research?pool=yieldblox&start=65943628&end=65943636) and expand **Run this investigation from code**. Copy the cURL command or use the tool name and arguments with your MCP client. The web request uses an exclusive end ledger. MCP uses a count, so the same eight ledgers start at 65,943,628 and end just before 65,943,636.

Choose **Follow this position**. Once the result arrives, both examples update to include the next 16 ledgers. Look for ledger 65,943,651 and a further withdrawal of 1.0804561 USDC. This free question covers a shorter interval than the recorded 24-ledger follow-up, so their report hashes differ.

An MCP client can run [Nightshift](api/taskpurse_mcp.py) directly with Python 3.13 and uv. The three tools read public records directly. They run over local stdio with no database, site, API key, wallet or payment service. Replace the path with the absolute path to this checkout’s `api` directory. Use `uv` as the command and the remaining words as individual arguments. Allow up to two minutes for public reads.

```sh
uv --directory /absolute/path/to/taskpurse/api run --frozen --isolated --group agent python -m taskpurse_mcp
```

Ask your agent to check YieldBlox from 65,943,628 for eight ledgers, then follow the original withdrawal position for 24 more. Require the first repeat ledger, amount, source link and content hash.

- `taskpurse_check_pool` takes `pool` (fixed or yieldblox), `start` and `count` (1–8). An unexplained transaction prevents confident attribution.
- `taskpurse_follow_position` also takes `follow` (1–32). It requires a single baseline withdrawal position. It reports gross withdrawals after that baseline. The result includes a reproducible SHA-256 of the full timeline with only local read times excluded.
- `taskpurse_check_transfer` takes `burn` and optional `recipient`, `credit_usdc` and `max_debit_usdc`. Pass `recorded` alone to check the Nightshift budget. Ask for the job ID, network evidence and any differences.

For the recorded question, the timeline content SHA-256 was `0d85fb80661a6676e63d9f0a3a6f238d2bcd77629d64cf5cf2e4e8623a2243dc`. The timeline includes the question, position, matches and pages. The [hash function](api/taskpurse/follow.py) omits local read times and retains ledger close times.

## What runs

```mermaid
flowchart TB
    Web[Next.js] --> API[FastAPI]
    API --> Engine[Nightshift]
    MCP[Read-only MCP tools] --> Engine
    Engine --> Sources[Stellar archive and Horizon]
    API --> Preview[Budget preview]
    Preview --> Fees[Circle sandbox quotes]
    Preview --> DB[(PostgreSQL)]
    API --> Replay[Run and treasury checks]
    API --> Check
    MCP --> Check[Transfer check]
    CLI[Local read-only command] --> Check
    Check --> Records
    Replay --> Records[Stellar Testnet, Circle Iris, Base Sepolia]
    Operator[Local operator CLI] --> DB
    Operator --> Treasury[Fixed Soroban treasury]
    Treasury --> CCTP[Circle CCTP]
    CCTP --> Buyer[Base Sepolia buyer]
    Operator --> Buyer
    Buyer -->|x402 order or authenticated lookup| Seller[Local research seller]
    Seller --> Engine
    Seller --> DB
    Seller -->|Settlement only| Facilitator[x402 facilitator]
```

Nightshift is deterministic. It compares contract events with pool balance changes, preserves seven decimal places and flags unexplained movements. Accounting for cash cannot establish motive. The app can cache public ledger reads for 15 minutes.

Only the [operator workflow](docs/operator.md) can sign. It stores each intent before submission and waits for a matching finalized credit before payment. A timeout leaves the original order pending. The [treasury](treasury/src/lib.rs) enforces the recipient, spending limits, protected balance, expiration and revocation. Local contract tests use a stand-in messenger.

## Stellar Testnet deployment

The [fixed treasury](https://stellar.expert/explorer/testnet/contract/CBJTRQ6FEFLZGJA5ORV5QEJLZD4TG5W7ZAXHGYISEMAX2UG5LAYL5CZG) was [created in ledger 6,249,083](https://horizon-testnet.stellar.org/transactions/f57d077d8c7f01dc4d85ff254f5ded5c473bd17a40abae425ab0c9955055e142). Its mandate expired on December 14, 2026 at 19:23:52 UTC. An expired mandate prevents new dispatch. Testnet resets and history retention may eventually remove records.

- Contract `CBJTRQ6FEFLZGJA5ORV5QEJLZD4TG5W7ZAXHGYISEMAX2UG5LAYL5CZG`
- Wasm SHA-256 `3beb841e82fe9292b2e3df82d06fb6aa87f4d5191ae4487999cdafc9e27b830a`
- The [current-state check](http://127.0.0.1:3032/api/v1/treasury) recomputes the deployment transaction and address, compares its constructor and code to the live contract, and reads the token balance and messenger allowance.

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

Set `REFERENCE_BURN=d4edaed00f7b72fe576e5f3f6ded637c2def17e625289d8dd2ca8611c8bc5326` to include the public example in the receipt suite. The optional browser batch also checks a separate treasury deposit while it remains in recent Stellar RPC history. Set `WEBGL=1` for the extra Chromium rendering check. The contract build uses Stellar CLI 30 and the Rust `wasm32v1-none` target. For a different host set `TASKPURSE_ORIGIN` and `TASKPURSE_API` before building the web app. The local launcher assumes the default loopback addresses.

## Dependencies

See [pnpm](web/pnpm-lock.yaml), [uv](api/uv.lock) and [Cargo](treasury/Cargo.lock) for exact versions. React, Next.js, Motion, Three.js, FastAPI, Pydantic, the MCP Python SDK and the Ethereum account libraries use MIT licenses. HTTPX and Uvicorn use BSD-3-Clause, Psycopg LGPL-3.0-only, and the Stellar and Soroban SDKs Apache-2.0. Archivo and IBM Plex Mono use OFL-1.1. Lucide uses ISC. GSAP has its own [standard license](https://gsap.com/standard-license/).
