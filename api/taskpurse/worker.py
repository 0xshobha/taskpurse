"""Read-only observers. Only a durable claim may advance a private job."""

import hashlib
import json
from uuid import UUID

import httpx

from . import receipts as proof
from . import store
from .budget import Book, BurnRecord, Job
from .ledger import Json, require


def job_key(job: UUID) -> bytes:
    return hashlib.sha256(b"taskpurse:job:v1" + job.bytes).digest()


def burn_record(tx: Json, treasury: str) -> BurnRecord:
    events = [
        e for op in tx["resultMetaJson"]["v4"]["operations"] for e in op["events"]
    ]
    keep = [
        (treasury, "dispatched"),
        (proof.MESSENGER, "deposit_for_burn"),
        (proof.TRANSMITTER, "message_sent"),
        (proof.ASSET, "transfer"),
        (proof.ASSET, "burn"),
    ]
    selected = [
        {
            "type": "contract",
            "contract_id": addr,
            "body": {"v0": proof.contract_event(events, addr, name)},
        }
        for addr, name in keep
    ]
    return BurnRecord(
        ledger=tx["ledger"], events_json=json.dumps(selected, separators=(",", ":"))
    )


def restored(burn: str, record: BurnRecord) -> Json:
    return {
        "txHash": burn,
        "status": "SUCCESS",
        "ledger": record.ledger,
        "resultMetaJson": {
            "v4": {"operations": [{"events": json.loads(record.events_json)}]}
        },
    }


def dispatch_identity(tx: Json, book: Book, j: Job) -> str:
    """An external burn, including one for an identical amount, cannot release work."""
    require(tx["txHash"] == j.burn and tx["status"] == "SUCCESS", "Burn hash mismatch")
    events = [
        e for op in tx["resultMetaJson"]["v4"]["operations"] for e in op["events"]
    ]
    dispatch = proof.contract_event(events, book.policy.treasury, "dispatched")
    data = proof.fields(dispatch)
    require(
        dispatch["topics"][1] == {"bytes": job_key(j.bid.job).hex()}
        and data["version"]["u32"] == j.version,
        "Different job or policy",
    )
    require(
        data["gross"]["i128"] == str(j.source_units)
        and data["max_fee"]["i128"] == str(10 * j.fee_micro)
        and int(data["remaining"]["i128"]) >= book.policy.floor_units,
        "Unexpected debit",
    )
    message = proof.contract_event(events, proof.TRANSMITTER, "message_sent")
    raw = bytes.fromhex(proof.fields(message)["message"]["bytes"])
    return hashlib.sha256(bytes.fromhex(tx["txHash"]) + raw).hexdigest()


def match(book: Book, j: Job, t: proof.Transfer) -> None:
    require(
        t.burn == j.burn
        and t.depositor == book.policy.treasury
        and t.recipient == book.policy.recipient,
        "Wrong sender or destination",
    )
    require(
        t.route == j.bid.route
        and t.gross_micro * 10 == j.source_units
        and t.max_fee_micro == j.fee_micro
        and t.net_micro >= j.missing
        and 0 <= t.fee_micro <= j.fee_micro
        and t.net_micro + t.fee_micro == t.gross_micro,
        "Amount or route changed",
    )


async def observe(
    http: httpx.AsyncClient,
    tenant: str,
    purse: UUID,
    lease: tuple[UUID, str, UUID],
    settlement: str | None = None,
) -> Book:
    job, stage, _ = lease
    with store.connect() as db:
        book = store.load(db, tenant, purse)
    j = book.selected(job)
    if stage != j.stage:
        raise ValueError("Stale state")
    if stage == "payment_pending" and settlement and j.payment_nonce:
        receipt = await proof.base_receipt(http, settlement)
        nonce = j.payment_nonce
        proof.payment(
            receipt,
            book.policy.recipient,
            j.bid.seller,
            proof.raw(nonce),
            j.bid.price_micro,
        )
        with store.connect() as db:
            return store.consume(
                db,
                tenant,
                purse,
                lease,
                lambda b, _: b.settled(job, nonce, settlement.lower()),
            )
    if stage not in ("burn_pending", "mint_pending") or not j.burn:
        raise ValueError("Nothing to reconcile")
    burn = j.burn
    tx = (
        restored(burn, j.source_record)
        if j.source_record
        else await proof.source(http, burn)
    )
    identity = dispatch_identity(tx, book, j)
    if stage == "burn_pending":
        record = burn_record(tx, book.policy.treasury)
        with store.connect() as db:
            return store.consume(
                db,
                tenant,
                purse,
                lease,
                lambda b, _: b.burned(job, burn, identity, record),
            )
    require(j.message == identity, "Different burn record")
    t = await proof.destination(http, tx)
    match(book, j, t)
    with store.connect() as db:
        return store.consume(
            db,
            tenant,
            purse,
            lease,
            lambda b, _: b.minted(
                job, identity, t.minted.lower(), t.net_micro, t.nonce.lower()
            ),
        )
