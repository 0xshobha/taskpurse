# Operating one TaskPurse test run

Run the [public research demo](../README.md) first. It starts PostgreSQL and the web app. That path cannot sign. This separate command-line workflow uses a fixed Stellar Testnet treasury and a local, first-party research seller. You can stop after the unsigned check.

## What the trial buys

Nightshift checks a position across the next 24 ledgers. The first investigation follows YieldBlox. A second job for Fixed V2 competes for the same funds. The service offers a single linked timeline, saved before settlement and recoverable after a restart. Its price is an operator-set test amount. You can reconstruct the interval for free with repeated eight-ledger public reads.

The trial starts with exactly 1.10 test USDC in the treasury and zero in the buyer. The treasury protects 0.40 and limits the lifetime debit to 0.66. It will allow at most 0.06 of forwarding fees, also capped at 12% of the shortfall. This trial rules out the second job on the lifetime cap. The separate browser example isolates the reserve rule.

The buyer accepts only the original 0.60 test USDC order from the configured seller on Base Sepolia. Circle forwarding supplies the destination transaction. The x402 facilitator handles settlement. Both the buyer and the seller belong to the test operator. Neither the price nor a completed trial establishes customer demand.

## Prepare an isolated profile

Use throwaway test identities. Keep the entire operator directory outside the checkout, readable only by its owner. Never paste a key into the web app. Keep the same directory, PostgreSQL volume, fixed Wasm and run ID for recovery.

1. Install Stellar CLI 30 and the Rust `wasm32v1-none` target. Run `./treasury/build` at the project root. The trial uses the fixed artifact only.
2. Set `D` to an absolute path for a new private directory. Use permissions 0700 on it and 0600 on files. Generate the Stellar CLI identities `tp-owner` and `tp-agent` with `stellar keys generate NAME --config-dir "$D"`. Keep them separate. Obtain their public addresses with `stellar keys public-key NAME --config-dir "$D"`.
3. Use two new Base Sepolia accounts with different addresses. Only the buyer needs to sign. The local test adapter expects the disposable buyer key as exactly 32 raw bytes or a single hex string in `$D/buyer.key`. Use a dedicated local test signer. The seller uses only the public payee address.
4. From the `api` directory, the following command creates a public profile and a unique run ID. Set `BUYER` and `PAYEE` to the two public 0x addresses. Run it once. No private keys are printed or included in the profile.

```sh
export D BUYER PAYEE
umask 077
uv run python - <<'PY'
import os, secrets, subprocess, uuid
from pathlib import Path
from taskpurse.testnet import Profile, contract_id

home = Path(os.environ["D"])
def public(role):
    return subprocess.check_output(
        ["stellar", "keys", "public-key", role, "--config-dir", str(home)], text=True
    ).strip()
owner = public("tp-owner")
salt = secrets.token_hex(32)
p = Profile(owner=owner, agent=public("tp-agent"), salt=salt,
            treasury=contract_id(owner, salt), buyer=os.environ["BUYER"].lower(),
            seller=os.environ["PAYEE"].lower())
with (home / "plan.json").open("x") as out:
    out.write(p.model_dump_json(by_alias=True))
with (home / "run").open("x") as out:
    out.write(str(uuid.uuid4()))
PY
```

## Check without sending

In a second terminal, from `api`, set the same public `PAYEE`. Start the seller with settlement disabled.

```sh
unset TASKPURSE_SETTLEMENT
TASKPURSE_PAYEE="$PAYEE" TASKPURSE_PRICE_MICRO=600000 \
  uv run uvicorn taskpurse.seller:app --host 127.0.0.1 --port 8133 --no-access-log
```

From `api` in the original terminal, run the unsigned check and read the local status.

```sh
uv run python -m taskpurse.testnet "$D/plan.json" --run "$(cat "$D/run")" --price-micro 600000
uv run python -m taskpurse.operator "$D"
```

Check both offers, the exact recipient, the code hash and forwarding fee. The envelopes in the first check use placeholder sequences. They count proposed operations. The operator prepares each real transaction separately with the current sequence and network fees. The status command reads local records only. It shows the next permitted step and a binding over the profile, run ID and Wasm.

## Authorized testnet operation only

Each signature is a separate explicit action. Use the exact profile and binding reviewed by the operator. For an authorized step, the command format is `uv run python -m taskpurse.operator "$D" --binding "$REVIEWED_BINDING" --permit "$STEP"`. Never loop over write steps. The trial caps its own combined Stellar network fee ceilings at 5 test XLM. Track any other account activity separately.

| Step | What to check |
| --- | --- |
| Prepare | Fund both addresses using Stellar Testnet Friendbot. Leave the Base buyer at zero USDC. |
| `trust` | The owner accepts the [official test USDC issuer](https://developers.circle.com/stablecoins/usdc-contract-addresses). After confirmation, use the [Circle faucet](https://faucet.circle.com/) for that owner on Stellar Testnet. Verify actual credit before depositing. |
| `upload` | The owner uploads the reviewed fixed Wasm. |
| `deploy` | The owner creates the treasury at the predicted address. The two-hour deadline runs from the first recorded setup operation. |
| `deposit` | The owner transfers 1.10 test USDC after the deployed mandate, zero starting balance and zero messenger allowance are checked. |
| `dispatch` | Only after authorization, restart the loopback seller with `TASKPURSE_SETTLEMENT=base-sepolia` and the same terms. The agent submits one selected job to the treasury. |
| `purchase` | After final mint verification, the buyer signs one exact payment authorization. Balance, remaining time, seller terms and the on-chain mandate are rechecked. |
| `retrieve` | The buyer signs a fresh authentication challenge for the original order. Delivery requires an independent reconstruction from public ledger data. |

After each transaction, run `uv run python -m taskpurse.operator "$D" --observe` when status shows `observe`. That command cannot sign. Run it again as needed after ledger confirmation or Base finality. A pending worker lease can take 30 seconds to clear, or 210 seconds for an interrupted report retrieval. Delivery and reconciliation use the original job. To view a completed answer again, use the status command.

- A recorded hash means an attempt was prepared. After a lost response, inspect that same hash. A failed or unresolved setup stops progress. Never reset local history to resend.
- If a local signer error leaves a minted job held with **Payment was not sent**, correct the signer format. After the original window ends, `--permit resume-unsent` with the reviewed binding can restore this same job once. It checks the original policy, the unpaid offer and the unused nonce. It cannot sign. A separate approved `purchase` still has to use that same nonce. A timeout after sending is ineligible. Use `--observe` for an uncertain response.
- When a mint arrives too late for the 180-second payment window, the Base credit stays on hold. A missing payment log alone cannot release an authorization.
- Stop the seller after the run. Keep the database and operator directory private. The fixed contract exposes owner-only pause, revoke and reclaim operations. These are outside the trial runner.
- The CLI is a test harness for an operator on a private machine. A hosted wallet service, key custody for other people and automated recovery of stranded funds are outside its scope.
