"""Durable, single-attempt seller orders. Authorization signatures are never stored."""

import hashlib
import secrets
from uuid import UUID

import httpx
from eth_hash.auto import keccak
from psycopg.types.json import Jsonb
from pydantic import BaseModel

from . import receipts as proof
from .commerce import Order, recovery_message, signer
from .follow import Timeline
from .ledger import require
from .pricing import BASE_USDC
from .store import connect


class Record(BaseModel):
    order: Order
    digest: str
    report: Timeline
    from_block: int
    expires: int
    transaction: str | None = None
    confirmed: bool = False


def prepare(order: Order, report: Timeline, block: int, expires: int) -> bool:
    digest = report.digest()
    report.validate_delivery(order.question, digest)
    with connect() as db:
        saved = db.execute(
            """INSERT INTO research_orders
        (id,payer,scope,seller,nonce,terms,digest,report,from_block,expires)
        VALUES(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING id""",
            (
                order.job,
                order.payer,
                order.question.scope(),
                order.seller,
                order.nonce(),
                Jsonb(order.model_dump(mode="json")),
                digest,
                Jsonb(report.model_dump(mode="json")),
                block,
                expires,
            ),
        ).fetchone()
        return saved is not None


def existing(order: Order) -> UUID | None:
    with connect() as db:
        rec = db.execute(
            """SELECT id FROM research_orders WHERE payer=%s AND seller=%s AND scope=%s""",
            (order.payer, order.seller, order.question.scope()),
        ).fetchone()
    return UUID(str(rec[0])) if rec else None


def load(job: UUID) -> Record:
    with connect() as db:
        row = db.execute(
            """SELECT terms,digest,report,from_block,expires,tx,confirmed
            FROM research_orders WHERE id=%s""",
            (job,),
        ).fetchone()
        if not row:
            raise LookupError
    return Record.model_validate(
        dict(
            zip(
                (
                    "order",
                    "digest",
                    "report",
                    "from_block",
                    "expires",
                    "transaction",
                    "confirmed",
                ),
                row,
                strict=True,
            )
        )
    )


def remember(job: UUID, tx: str, *, confirmed: bool = False) -> None:
    require(len(proof.raw(tx)) == 32, "Invalid settlement identifier")
    with connect() as db:
        row = db.execute(
            """UPDATE research_orders SET tx=%s, confirmed=confirmed OR %s
          WHERE id=%s AND (tx IS NULL OR tx=%s) RETURNING id""",
            (tx.lower(), confirmed, job, tx.lower()),
        ).fetchone()
        require(row, "Conflicting settlement identifier")


def challenge(job: UUID) -> str:
    key = secrets.token_hex(32)
    with connect() as db:
        db.execute("DELETE FROM lookup_challenges WHERE deadline <= clock_timestamp()")
        found = db.execute(
            """INSERT INTO lookup_challenges(digest,job)
            SELECT %s,id FROM research_orders WHERE id=%s RETURNING job""",
            (hashlib.sha256(key.encode()).hexdigest(), job),
        ).fetchone()
        if not found:
            raise LookupError
    return key


def authenticate(job: UUID, token: str, signature: str) -> Record:
    item = load(job)
    require(
        signer(recovery_message(item.order, token), signature) == item.order.payer,
        "Wrong buyer",
    )
    with connect() as db:
        row = db.execute(
            """DELETE FROM lookup_challenges WHERE digest=%s AND job=%s
            AND deadline > clock_timestamp() RETURNING job""",
            (hashlib.sha256(token.encode()).hexdigest(), job),
        ).fetchone()
        require(row, "Expired or already used")
    return item


async def locate(http: httpx.AsyncClient, order: Order, from_block: int) -> str:
    # A dropped /settle response must never prompt a second payment. Look for
    # this exact authorization in the bounded interval after the saved intent.
    head = await proof.rpc(
        http, proof.BASE, "eth_getBlockByNumber", ["finalized", False]
    )
    high = min(from_block + 1999, int(head["number"], 16))
    if high < from_block:
        raise proof.Pending("Waiting for finality")
    topics = [
        "0x" + keccak(b"AuthorizationUsed(address,bytes32)").hex(),
        "0x" + proof.word(order.payer).hex(),
        order.nonce(),
    ]
    # Base Sepolia accepts at most 200 blocks in a log query. A 180-second
    # authorization can span 900 blocks at the observed 200 ms block time.
    for first in range(from_block, high + 1, 200):
        logs = await proof.rpc(
            http,
            proof.BASE,
            "eth_getLogs",
            [
                {
                    "address": BASE_USDC,
                    "fromBlock": hex(first),
                    "toBlock": hex(min(first + 199, high)),
                    "topics": topics,
                }
            ],
        )
        if logs:
            (log,) = logs
            return str(log["transactionHash"])
    raise proof.Pending("No confirmed authorization")


async def verified(http: httpx.AsyncClient, rec: Record) -> Record:
    rec.report.validate_delivery(rec.order.question, rec.digest)
    if not rec.confirmed:
        tx = rec.transaction or await locate(http, rec.order, rec.from_block)
        receipt = await proof.base_receipt(http, tx)
        proof.payment(
            receipt,
            rec.order.payer,
            rec.order.seller,
            proof.raw(rec.order.nonce()),
            rec.order.price,
        )
        remember(rec.order.job, tx, confirmed=True)
        rec.transaction = tx.lower()
        rec.confirmed = True
    return rec
