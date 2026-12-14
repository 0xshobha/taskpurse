"""Replay one published test run. Reads only public inputs, never the operator database."""

import asyncio
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import httpx
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from stellar_sdk import Address, StrKey, scval, xdr

from . import deployment as dep
from . import receipts as proof
from . import testnet
from .commerce import Order
from .follow import FollowUp, Timeline, distribution, investigate
from .ledger import Json, money, require
from .worker import job_key

# Public identifiers, independently checked on each request.
DEPOSIT = "8f2151bd9c4f14c10cd3df33bb3411e462c3187fdc2ac37e95ea41fae7ed845d"
BURN = "d4edaed00f7b72fe576e5f3f6ded637c2def17e625289d8dd2ca8611c8bc5326"
MINT = "0x47717776ffd1677974d97e9a67b315c10f4b5c2bedf10716d0c77b58cbdd0720"
SETTLEMENT = "0x17e2f00da6d9deb2f6191640a840d7774f676511722a962d58670473f7c91d49"
SELLER = "0x92e7cf1a964b896115feae258659349906de9a12"
JOB = UUID("d475a6db-8a1a-5fca-84c0-15360932ef7e")
QUESTION = testnet.questions()[0]
# Local delivery evidence. Neither chain attests to the contents of the report.
DELIVERED_CONTENT = "0d85fb80661a6676e63d9f0a3a6f238d2bcd77629d64cf5cf2e4e8623a2243dc"
router = APIRouter(prefix="/v1/run")


class Settlement(BaseModel):
    transaction: str
    block: int
    buyer: str
    seller: str
    amount_micro: int
    nonce: str


def check_sale(receipt: Json, mint: proof.Mint) -> Settlement:
    """Bind a finalized USDC transfer to the exact original question and buyer."""
    order = Order(
        job=JOB, question=QUESTION, payer=mint.recipient, seller=SELLER, price=600000
    )
    block = int(receipt["blockNumber"], 16)
    require(
        receipt["transactionHash"] == SETTLEMENT
        and mint.minted == MINT
        and block > mint.block
        and mint.net_micro == order.price,
        "Settlement must follow the verified mint",
    )
    proof.payment(
        receipt, order.payer, order.seller, proof.raw(order.nonce()), order.price
    )
    return Settlement(
        transaction=SETTLEMENT,
        block=block,
        buyer=order.payer,
        seller=order.seller,
        amount_micro=order.price,
        nonce=order.nonce(),
    )


class Run(BaseModel):
    checked_at: datetime
    treasury: dep.Mandate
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
    event_commitment: str
    wasm_upload: str
    dispatch_fee_xlm: str
    settlement_hash: str
    settlement_block: int | None
    settlement: Settlement | None


def invocation(
    data: Json, expected: str, signer: str, target: str, method: str
) -> list[object]:
    op = dep.signed_operation(data, expected, signer)
    call = op.host_function.invoke_contract
    if call is None:
        raise ValueError("Missing invocation")
    require(
        Address.from_xdr_sc_address(call.contract_address).address == target
        and call.function_name.sc_symbol == method.encode(),
        "Wrong invocation",
    )
    return [scval.to_native(a) for a in call.args]


def debit(t: dep.Mandate, deposit: Json, burn: Json) -> tuple[int, int, int]:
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
        and gross <= int(t.cap.replace(".", ""))
        and datetime.fromisoformat(burn["created_at"]) < t.expires
        and initial - gross >= int(t.protected_floor.replace(".", "")),
        "The dispatch does not match the reserve or treasury",
    )
    return initial, gross, cap


def committed_events(source: Json, events: list[Json]) -> tuple[str, Json]:
    """Rebuild Stellar's success preimage. No raw transaction metadata is needed."""
    result = xdr.TransactionResult.from_xdr(source["result_xdr"])
    if (
        result.result.code != xdr.TransactionResultCode.txSUCCESS
        or not result.result.results
    ):
        raise ValueError("Missing successful Stellar result")
    (operation,) = result.result.results
    invoke = operation.tr.invoke_host_function_result if operation.tr else None
    if not invoke or not invoke.success:
        raise ValueError("No contract invocation result")
    preimage = xdr.InvokeHostFunctionSuccessPreImage.from_json_dict(
        {"return_value": "void", "events": events}
    )
    digest = hashlib.sha256(preimage.to_xdr_bytes()).digest()
    require(
        digest == invoke.success.hash
        and source["hash"] == BURN
        and source["successful"] is True,
        "Dispatch events do not match the Stellar result",
    )
    verified = preimage.to_json_dict()["events"]
    # XDR JSON uses a raw 32-byte hash. The RPC contract-event reader
    # expects the same bytes encoded as a Stellar contract address.
    for event in verified:
        event["contract_id"] = StrKey.encode_contract(
            bytes.fromhex(event["contract_id"])
        )
    return digest.hex(), {
        "txHash": BURN,
        "ledger": source["ledger"],
        "status": "SUCCESS",
        "resultMetaJson": {"v4": {"operations": [{"events": verified}]}},
    }


def dispatched(events: Json, initial: int, gross: int, cap: int) -> None:
    rows = events["resultMetaJson"]["v4"]["operations"][0]["events"]
    event = proof.contract_event(rows, dep.CONTRACT, "dispatched")
    data = proof.fields(event)
    require(
        event["topics"][1] == {"bytes": job_key(JOB).hex()}
        and data["gross"] == {"i128": str(gross)}
        and data["remaining"] == {"i128": str(initial - gross)}
        and data["max_fee"] == {"i128": str(cap)}
        and data["version"] == {"u32": 1},
        "Wrong dispatch event",
    )


async def replay(request: Request) -> Run:
    h: httpx.AsyncClient = request.app.state.http
    upload, creation, deposit, source, iris, head, raw, sale = await asyncio.gather(
        h.get(proof.HORIZON + "/transactions/" + dep.UPLOAD),
        h.get(proof.HORIZON + "/transactions/" + dep.DEPLOY),
        h.get(proof.HORIZON + "/transactions/" + DEPOSIT),
        h.get(proof.HORIZON + "/transactions/" + BURN),
        h.get(proof.IRIS, params={"transactionHash": BURN}),
        proof.rpc(h, proof.BASE, "eth_getBlockByNumber", ["finalized", False]),
        proof.rpc(h, proof.BASE, "eth_getTransactionReceipt", [MINT]),
        proof.rpc(h, proof.BASE, "eth_getTransactionReceipt", [SETTLEMENT]),
    )
    t = dep.historical(
        upload.raise_for_status().json(), creation.raise_for_status().json()
    )
    initial, gross, cap = debit(
        t, deposit.raise_for_status().json(), source.raise_for_status().json()
    )
    finalized = int(head["number"], 16)
    block = int(raw["blockNumber"], 16) if raw else None
    sale_block = int(sale["blockNumber"], 16) if sale else None
    mint = None
    settlement = None
    commitment, events = committed_events(
        source.json(),
        json.loads(Path(__file__).with_name("dispatch-events.json").read_text()),
    )
    dispatched(events, initial, gross, cap)
    if block is not None and block <= finalized:
        (attested,) = iris.raise_for_status().json()["messages"]
        require(
            (attested.get("destinationMintTxHash") or attested.get("forwardTxHash"))
            == MINT,
            "Circle did not match the transaction",
        )
        receipt = await proof.base_receipt(h, MINT)
        transfer = proof.reconcile(events, attested, receipt)
        require(transfer.depositor == dep.CONTRACT, "Unexpected depositor")
        mint = transfer
        require(
            mint.route == "forward"
            and mint.recipient == t.recipient
            and mint.gross_micro * 10 == gross
            and mint.max_fee_micro * 10 == cap,
            "Message does not match the signed dispatch",
        )
        if sale_block is not None and sale_block <= finalized:
            settlement = check_sale(await proof.base_receipt(h, SETTLEMENT), mint)
            require(settlement.block == sale_block, "Payment moved to another block")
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
        event_commitment=commitment,
        wasm_upload=dep.UPLOAD,
        dispatch_fee_xlm=money(int(source.json()["fee_charged"])),
        settlement_hash=SETTLEMENT,
        settlement_block=sale_block,
        settlement=settlement,
    )


@router.get("")
async def public_run(request: Request) -> Run:
    """Replay the signed funding operations, job binding, code identity, mint and Base payment."""
    try:
        async with asyncio.timeout(42):
            return await replay(request)
    except Exception as exc:
        raise HTTPException(
            503, "Unable to verify the public testnet run. No transaction was sent."
        ) from exc


class Reconstruction(FollowUp):
    content_sha256: str
    recorded_content_sha256: str
    matches_delivery: bool

    @classmethod
    def compare(cls, report: Timeline) -> "Reconstruction":
        digest = report.content_digest()
        return cls(
            **report.model_dump(),
            distribution=distribution(report),
            content_sha256=digest,
            recorded_content_sha256=DELIVERED_CONTENT,
            matches_delivery=digest == DELIVERED_CONTENT,
        )


@router.get("/research")
async def public_research(request: Request) -> Reconstruction:
    """Recompute the public trial question with no wallet and no payment."""
    try:
        async with asyncio.timeout(95):
            report = await investigate(
                request.app.state.archive, request.app.state.http, QUESTION
            )
            return Reconstruction.compare(report)
    except Exception as exc:
        raise HTTPException(
            503,
            "Could not check every ledger in this investigation. Retry the same interval.",
        ) from exc
