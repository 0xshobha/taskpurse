"""Replay one published test run. Reads only public inputs, never the operator database."""

import asyncio
from datetime import UTC, datetime
from uuid import UUID

import httpx
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from stellar_sdk import Address, InvokeHostFunction, Keypair, TransactionEnvelope, scval

from . import deployment as dep
from . import receipts as proof
from . import testnet
from .follow import FollowUp, distribution, investigate
from .ledger import Json, money, require
from .worker import job_key

# Public identifiers, independently checked on each request.
DEPOSIT = "8f2151bd9c4f14c10cd3df33bb3411e462c3187fdc2ac37e95ea41fae7ed845d"
BURN = "d4edaed00f7b72fe576e5f3f6ded637c2def17e625289d8dd2ca8611c8bc5326"
MINT = "0x47717776ffd1677974d97e9a67b315c10f4b5c2bedf10716d0c77b58cbdd0720"
JOB = UUID("d475a6db-8a1a-5fca-84c0-15360932ef7e")
QUESTION = testnet.questions()[0]
router = APIRouter(prefix="/v1/run")


class Run(BaseModel):
    checked_at: datetime
    treasury: dep.Treasury
    deposit: str
    dispatch: str
    job: UUID
    scope: str
    initial: str
    sent: str
    forwarding_limit: str
    after_dispatch: str
    mint_hash: str
    mint_block: int | None
    finalized_block: int
    mint: proof.Mint | None
    rpc_events_checked: bool


def invocation(
    data: Json, expected: str, signer: str, target: str, method: str
) -> list[object]:
    tx = TransactionEnvelope.from_xdr(data["envelope_xdr"], testnet.PASSPHRASE)
    require(
        data["successful"] is True
        and tx.hash_hex() == expected == data["hash"]
        and tx.transaction.source.account_id == signer,
        "Transaction or signer mismatch",
    )
    (sig,) = tx.signatures
    Keypair.from_public_key(signer).verify(tx.hash(), sig.signature)
    (op,) = tx.transaction.operations
    if not isinstance(op, InvokeHostFunction) or op.source:
        raise ValueError("Unsupported operation")
    call = op.host_function.invoke_contract
    if call is None:
        raise ValueError("Missing invocation")
    require(
        Address.from_xdr_sc_address(call.contract_address).address == target
        and call.function_name.sc_symbol == method.encode(),
        "Wrong invocation",
    )
    return [scval.to_native(a) for a in call.args]


def debit(t: dep.Treasury, deposit: Json, burn: Json) -> tuple[int, int, int]:
    owner, recipient, initial = invocation(
        deposit, DEPOSIT, t.owner, proof.ASSET, "transfer"
    )
    job, version, gross, cap, forward = invocation(
        burn, BURN, t.agent, dep.CONTRACT, "dispatch"
    )
    if type(initial) is not int or type(gross) is not int or type(cap) is not int:
        raise ValueError("Expected integer USDC amounts")
    require(
        t.ledger < deposit["ledger"] < burn["ledger"]
        and owner == Address(t.owner)
        and recipient == Address(dep.CONTRACT)
        and job == job_key(JOB)
        and version == 1
        and forward is True,
        "Unexpected funding chain",
    )
    require(
        0 <= cap < gross <= initial
        and not cap % 10
        and not gross % 10
        and money(gross) == t.spent
        and initial - gross >= int(t.protected_floor.replace(".", "")),
        "The dispatch does not match the reserve or treasury",
    )
    return initial, gross, cap


async def replay(request: Request) -> Run:
    h: httpx.AsyncClient = request.app.state.http
    t, deposit, source, iris, head, raw = await asyncio.gather(
        dep.current(request),
        h.get(proof.HORIZON + "/transactions/" + DEPOSIT),
        h.get(proof.HORIZON + "/transactions/" + BURN),
        h.get(proof.IRIS, params={"transactionHash": BURN}),
        proof.rpc(h, proof.BASE, "eth_getBlockByNumber", ["finalized", False]),
        proof.rpc(h, proof.BASE, "eth_getTransactionReceipt", [MINT]),
    )
    initial, gross, cap = debit(
        t, deposit.raise_for_status().json(), source.raise_for_status().json()
    )
    finalized = int(head["number"], 16)
    block = int(raw["blockNumber"], 16) if raw else None
    mint = None
    full = False
    if block is not None and block <= finalized:
        (attested,) = iris.raise_for_status().json()["messages"]
        require(
            (attested.get("destinationMintTxHash") or attested.get("forwardTxHash"))
            == MINT,
            "Circle did not match the transaction",
        )
        receipt = await proof.base_receipt(h, MINT)
        mint = proof.attested_mint(attested, receipt, dep.CONTRACT)
        require(
            mint.route == "forward"
            and mint.recipient == t.recipient
            and mint.gross_micro * 10 == gross
            and mint.max_fee_micro * 10 == cap,
            "Message does not match the signed dispatch",
        )
        # The archive view works independently from the worker. Only the worker
        # can use a saved burn event, and only for its own original intent.
        try:
            events = await proof.source(h, BURN)
        except proof.Pending:
            health = await proof.rpc(h, proof.STELLAR, "getHealth", {})
            require(
                health["oldestLedger"] > source.json()["ledger"],
                "Stellar events not available yet",
            )
        else:
            proof.reconcile(events, attested, receipt)
            full = True
    return Run(
        checked_at=datetime.now(UTC),
        treasury=t,
        deposit=DEPOSIT,
        dispatch=BURN,
        job=JOB,
        scope=QUESTION.scope(),
        initial=money(initial),
        sent=money(gross),
        forwarding_limit=money(cap),
        after_dispatch=money(initial - gross),
        mint_hash=MINT,
        mint_block=block,
        finalized_block=finalized,
        mint=mint,
        rpc_events_checked=full,
    )


@router.get("")
async def public_run(request: Request) -> Run:
    """Replay the signed funding operations, job binding, code identity and final Base mint."""
    try:
        async with asyncio.timeout(42):
            return await replay(request)
    except Exception as exc:
        raise HTTPException(
            503, "Unable to verify the public testnet run. No transaction was sent."
        ) from exc


class Reconstruction(FollowUp):
    content_sha256: str


@router.get("/research")
async def public_research(request: Request) -> Reconstruction:
    """Recompute the public trial question with no wallet and no payment."""
    try:
        async with asyncio.timeout(95):
            report = await investigate(
                request.app.state.archive, request.app.state.http, QUESTION
            )
            return Reconstruction(
                **report.model_dump(),
                distribution=distribution(report),
                content_sha256=report.content_digest(),
            )
    except Exception as exc:
        raise HTTPException(
            503,
            "Could not check every ledger in this investigation. Retry the same interval.",
        ) from exc
