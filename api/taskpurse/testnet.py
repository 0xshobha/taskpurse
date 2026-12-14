"""Unsigned Stellar Testnet setup and shortfall planning. Uses public inputs only."""

import argparse
import asyncio
import hashlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid5

import httpx
from pydantic import BaseModel, ConfigDict, Field, model_validator
from stellar_sdk import (
    Account,
    Address,
    Asset,
    Network,
    SorobanServer,
    StrKey,
    TransactionBuilder,
    TransactionEnvelope,
    scval,
    xdr,
)

from . import buyer
from . import receipts as proof
from .budget import Bid, Book, Job, Policy
from .commerce import FACILITATOR, NETWORK, Order
from .follow import Investigation
from .ledger import Json, require
from .pricing import FEE_URL, forward_fee
from .worker import job_key

PASSPHRASE = Network.TESTNET_NETWORK_PASSPHRASE
ISSUER = "GBBD47IF6LWK7P7MDEVSCWR7DPUWV3NY3DTQEVFL4NAT4AQH3ZLLFLA5"
USDC = Asset("USDC", ISSUER)
WASM = (
    Path(__file__).resolve().parents[2]
    / "treasury"
    / "target"
    / "fixed"
    / "taskpurse.wasm"
)


def contract_id(owner: str, salt: str) -> str:
    pre = xdr.ContractIDPreimage(
        xdr.ContractIDPreimageType.CONTRACT_ID_PREIMAGE_FROM_ADDRESS,
        from_address=xdr.ContractIDPreimageFromAddress(
            Address(owner).to_xdr_sc_address(), xdr.Uint256(bytes.fromhex(salt))
        ),
    )
    identity = xdr.HashIDPreimage(
        xdr.EnvelopeType.ENVELOPE_TYPE_CONTRACT_ID,
        contract_id=xdr.HashIDPreimageContractID(
            xdr.Hash(Network(PASSPHRASE).network_id()), pre
        ),
    )
    return StrKey.encode_contract(hashlib.sha256(identity.to_xdr_bytes()).digest())


class Profile(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", populate_by_name=True)
    owner: str = Field(alias="tp-owner")
    agent: str = Field(alias="tp-agent")
    buyer: str = Field(pattern="^0x[0-9a-f]{40}$")
    seller: str = Field(pattern="^0x[0-9a-f]{40}$")
    salt: str = Field(pattern="^[a-f0-9]{64}$")
    treasury: str

    @model_validator(mode="after")
    def consistent(self) -> "Profile":
        require(
            StrKey.is_valid_ed25519_public_key(self.owner)
            and StrKey.is_valid_ed25519_public_key(self.agent)
            and self.agent != self.owner,
            "Use two distinct disposable test accounts",
        )
        require(USDC.contract_id(PASSPHRASE) == proof.ASSET, "Unexpected USDC")
        require(
            self.treasury == contract_id(self.owner, self.salt), "Wrong contract ID"
        )
        return self

    def policy(self, expiry: datetime, base: int) -> Policy:
        # This deliberately narrow trial can only fund one forward transfer.
        return Policy(
            treasury=self.treasury,
            agent=self.agent,
            recipient=self.buyer,
            seller=self.seller,
            stellar_units=11_000_000,
            source_allowance_units=6_600_000,
            floor_units=4_000_000,
            base_micro=base,
            period_micro=1_320_000,
            per_job_micro=660_000,
            max_fee_micro=60_000,
            max_fee_bps=1200,
            expires=expiry,
        )

    def orders(
        self, run: UUID, questions: list[Investigation], price: int
    ) -> list[Order]:
        return [
            Order(
                job=uuid5(run, q.scope()),
                question=q,
                payer=self.buyer,
                seller=self.seller,
                price=price,
            )
            for q in questions
        ]


def mandate(profile: Profile, p: Policy) -> xdr.SCVal:
    require(p == profile.policy(p.expires, p.base_micro), "Unexpected trial terms")
    assert p.source_allowance_units is not None
    return scval.to_struct(
        {
            "owner": scval.to_address(profile.owner),
            "agent": scval.to_address(p.agent),
            "asset": scval.to_address(proof.ASSET),
            "messenger": scval.to_address(proof.MESSENGER),
            "recipient": scval.to_bytes(proof.word(p.recipient)),
            "floor": scval.to_int128(p.floor_units),
            "per_job": scval.to_int128(p.per_job_micro * 10),
            "allowance": scval.to_int128(p.source_allowance_units),
            "fee_cap": scval.to_int128(p.max_fee_micro * 10),
            "fee_bps": scval.to_uint32(p.max_fee_bps),
            "expires": scval.to_uint64(int(p.expires.timestamp())),
        }
    )


def builder(source: Account) -> TransactionBuilder:
    return TransactionBuilder(source, network_passphrase=PASSPHRASE, base_fee=100)


def setup(
    action: str, profile: Profile, p: Policy, source: Account, wasm: bytes
) -> TransactionEnvelope:
    require(
        source.account.account_id == profile.owner
        and p == profile.policy(p.expires, p.base_micro),
        "Wrong owner or terms",
    )
    t = builder(source)
    if action == "trust":
        t.append_change_trust_op(USDC)
    elif action == "upload":
        t.append_upload_contract_wasm_op(wasm)
    elif action == "deploy":
        t.append_create_contract_op(
            hashlib.sha256(wasm).digest(),
            profile.owner,
            constructor_args=[mandate(profile, p)],
            salt=bytes.fromhex(profile.salt),
        )
    elif action == "deposit":
        t.append_invoke_contract_function_op(
            proof.ASSET,
            "transfer",
            [
                scval.to_address(profile.owner),
                scval.to_address(profile.treasury),
                scval.to_int128(p.stellar_units),
            ],
        )
    else:
        raise ValueError("Unsupported operation")
    return t.set_timeout(120).build()


def dispatch(
    profile: Profile, b: Book, job: UUID, source: Account, fee: int, minimum: int
) -> TransactionEnvelope:
    j = b.selected(job)
    require(
        source.account.account_id == profile.agent
        and b.policy == profile.policy(b.policy.expires, b.policy.base_micro),
        "Unexpected agent or mandate",
    )
    b.check_terms(j, j.bid, datetime.now(UTC))
    require(
        j.stage == "reserved"
        and j.bid.route == "forward"
        and not j.burn
        and 0 <= minimum <= fee * 10
        and fee == j.fee_micro
        and j.source_units == 10 * (j.missing + fee)
        and j.source_units <= 6_600_000
        and b.free_source >= b.policy.floor_units,
        "Requote or check the held amount",
    )
    return (
        builder(source)
        .append_invoke_contract_function_op(
            profile.treasury,
            "dispatch",
            [
                scval.to_bytes(job_key(job)),
                scval.to_uint32(j.version),
                scval.to_int128(j.source_units),
                scval.to_int128(10 * fee),
                scval.to_bool(True),
            ],
        )
        .set_timeout(90)
        .build()
    )


def read_value(
    agent: str, contract: str, name: str, args: list[xdr.SCVal]
) -> xdr.SCVal:
    server = SorobanServer(proof.STELLAR)
    require(server.get_network().passphrase == PASSPHRASE, "Wrong Stellar network")
    read = (
        builder(Account(agent, 0))
        .append_invoke_contract_function_op(contract, name, args)
        .set_timeout(120)
        .build()
    )
    result = server.simulate_transaction(read)
    if result.error or not result.results or len(result.results) != 1:
        raise ValueError("Unable to verify the contract response")
    return xdr.SCVal.from_xdr(result.results[0].xdr)


def minimum_fee(profile: Profile, gross: int) -> int:
    return scval.from_int128(
        read_value(
            profile.agent,
            proof.MESSENGER,
            "get_min_fee_amount",
            [scval.to_address(proof.ASSET), scval.to_int128(gross)],
        )
    )


def verify_state(profile: Profile, p: Policy, *, spent: int, funded: bool) -> None:
    state = scval.from_struct(read_value(profile.agent, profile.treasury, "state", []))
    require(
        state["mandate"].to_xdr_bytes() == mandate(profile, p).to_xdr_bytes()
        and scval.from_int128(state["spent"]) == spent
        and scval.from_uint32(state["version"]) == 1
        and not scval.from_bool(state["paused"])
        and not scval.from_bool(state["revoked"]),
        "On-chain mandate or spending changed",
    )
    owner = scval.to_address(profile.treasury)
    balance = scval.from_int128(
        read_value(profile.agent, proof.ASSET, "balance", [owner])
    )
    allowance = scval.from_int128(
        read_value(
            profile.agent,
            proof.ASSET,
            "allowance",
            [owner, scval.to_address(proof.MESSENGER)],
        )
    )
    require(
        balance == (p.stellar_units - spent if funded else 0)
        and (not funded or balance >= p.floor_units)
        and allowance == 0,
        "Unexpected treasury balance or outstanding allowance",
    )


def bids(orders: list[Order], fee: int, deadline: datetime) -> list[Bid]:
    return [
        Bid(
            job=o.job,
            scope=o.question.scope(),
            seller=o.seller,
            priority=len(orders) - i,
            price_micro=o.price,
            fee_micro=fee,
            route="forward",
            expires=deadline,
        )
        for i, o in enumerate(orders)
    ]


async def preflight(
    http: httpx.AsyncClient, profile: Profile, orders: list[Order], wasm: bytes
) -> Json:
    require(
        len(orders) == 2
        and all(
            o.payer == profile.buyer and o.seller == profile.seller for o in orders
        ),
        "Wrong trial orders",
    )
    enabled = await asyncio.gather(*(buyer.quote(http, o) for o in orders))
    supported = (
        (await http.get(FACILITATOR + "/supported")).raise_for_status().json()["kinds"]
    )
    require(
        any(
            k["network"] == NETWORK and k["scheme"] == "exact" and k["x402Version"] == 2
            for k in supported
        ),
        "Unsupported facilitator",
    )
    base = await buyer.balance(http, profile.buyer)
    fee = forward_fee((await http.get(FEE_URL)).raise_for_status().json())
    now = datetime.now(UTC)
    p = profile.policy(now + timedelta(hours=2), base)
    offers = bids(orders, fee, now + timedelta(minutes=2))
    book = Book(policy=p, jobs=[Job(bid=b) for b in offers])
    book.allocate(now)
    setup_ops = ("trust", "upload", "deploy", "deposit")
    ops = [setup(op, profile, p, Account(profile.owner, 0), wasm) for op in setup_ops]
    accounts = []
    for address in [profile.owner, profile.agent]:
        resp = await http.get(proof.HORIZON + "/accounts/" + address)
        if resp.status_code == 404:
            accounts.append("unfunded")
        else:
            accounts.append(
                "exists"
                if resp.raise_for_status().json()["id"] == address
                else "unverified"
            )
    minimum = None
    if book.allocated and book.allocated[0].stage == "reserved":
        j = book.allocated[0]
        minimum = await asyncio.to_thread(minimum_fee, profile, j.source_units)
        ops.append(
            dispatch(profile, book, j.bid.job, Account(profile.agent, 0), fee, minimum)
        )
    require(
        all(not tx.signatures and len(tx.transaction.operations) == 1 for tx in ops),
        "Unexpected envelope",
    )
    return {
        "mode": "unsigned only",
        "wasm_sha256": hashlib.sha256(wasm).hexdigest(),
        "treasury": profile.treasury,
        "operator_accounts": accounts,
        "settlement_enabled": all(enabled),
        "unsigned_envelopes": len(ops),
        "onchain_minimum_stellar_units": minimum,
        "quoted_forward_fee_micro": fee,
        "base_micro": base,
        "remaining_stellar_units": book.free_source,
        "floor_units": p.floor_units,
        "treasury_allowance_units": p.source_allowance_units,
        "jobs": [
            {
                "scope": x.bid.scope,
                "decision": x.stage,
                "reason": x.reason,
                "gross_stellar_units": x.source_units,
            }
            for x in book.jobs
        ],
    }


def questions() -> list[Investigation]:
    return [
        Investigation(pool="yieldblox", start=65943628, end=65943636, follow=24),
        Investigation(pool="fixed", start=65934719, end=65934720, follow=24),
    ]


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "profile", type=Path, help="Public trial addresses and deployment salt"
    )
    parser.add_argument("--price-micro", type=int, required=True)
    parser.add_argument("--run", type=UUID, required=True)
    args = parser.parse_args()
    p = Profile.model_validate_json(args.profile.read_text())
    async with httpx.AsyncClient(timeout=20) as http:
        summary = await preflight(
            http,
            p,
            p.orders(args.run, questions(), args.price_micro),
            WASM.read_bytes(),
        )
        print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
