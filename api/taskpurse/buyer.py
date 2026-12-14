"""One funded job, one authorization. All restart paths use read-only recovery."""

import re
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from uuid import UUID

import httpx
from eth_account.messages import SignableMessage
from eth_hash.auto import keccak
from psycopg.types.json import Jsonb

from . import orders, receipts, store, worker
from .archive import Archive
from .budget import Bid, Book
from .commerce import (
    SERVICE,
    WINDOW,
    Order,
    pack,
    payment_message,
    recovery_message,
    signer,
    unpack,
)
from .follow import Timeline, investigate
from .ledger import Gap, Json, require
from .pricing import BASE_USDC

type Lease = tuple[UUID, str, UUID]
type Sign = Callable[[SignableMessage], str]


def body(o: Order) -> Json:
    return {"payer": o.payer, "question": o.question.model_dump(mode="json")}


def bind(o: Order, b: Book, lease: Lease) -> Bid:
    j = b.selected(o.job)
    require(
        lease[:2] == (o.job, j.stage)
        and b.policy.recipient == o.payer
        and b.policy.seller == o.seller == j.bid.seller
        and j.bid.price_micro == o.price
        and j.bid.scope == o.question.scope(),
        "Order does not belong to this job",
    )
    return j.bid


class PriorOrder(Gap):
    def __init__(self, job: UUID) -> None:
        self.job = job
        super().__init__("Retrieve the existing order before authorizing any payment")


async def quote(http: httpx.AsyncClient, o: Order) -> bool:
    response = await http.post(o.resource()["url"], json=body(o))
    if response.status_code == 202:
        raise PriorOrder(UUID(response.json()["job"]))
    require(
        response.status_code == 402,
        "No fresh quote. Check prior orders before spending.",
    )
    payload = unpack(response.headers["payment-required"])
    info = response.json()
    require(
        payload == o.offer()
        and info["nonce"] == o.nonce()
        and info["scope"] == o.question.scope(),
        "Price, payee, network or requested work changed",
    )
    return info["settlement_enabled"] is True


async def balance(
    http: httpx.AsyncClient, address: str, *, finalized: bool = True
) -> int:
    require(
        int(await receipts.rpc(http, receipts.BASE, "eth_chainId", []), 16) == 84532,
        "Wrong network",
    )
    data = "0x70a08231" + receipts.word(address).hex()
    value = await receipts.rpc(
        http,
        receipts.BASE,
        "eth_call",
        [{"data": data, "to": BASE_USDC}, "finalized" if finalized else "latest"],
    )
    require(len(receipts.raw(value)) == 32, "No verified USDC balance")
    return int(value, 16)


def window_fits(b: Book, now: datetime) -> bool:
    return now.timestamp() + WINDOW < b.policy.expires.timestamp()


async def purchase(
    http: httpx.AsyncClient,
    tenant: str,
    purse: UUID,
    lease: Lease,
    o: Order,
    authorize: Sign,
) -> None:
    with store.connect() as db:
        book = store.load(db, tenant, purse)
    bid = bind(o, book, lease)
    require(lease[1] == "funded" and await quote(http, o), "Order is not payable")
    require(
        min(await balance(http, o.payer), await balance(http, o.payer, finalized=False))
        >= o.price,
        "Insufficient settled USDC",
    )
    block = int(await receipts.rpc(http, receipts.BASE, "eth_blockNumber", []), 16)
    refreshed = bid.model_copy(
        update={"expires": datetime.now(UTC) + timedelta(seconds=WINDOW)}
    )

    def intent(b: Book, now: datetime) -> None:
        require(
            window_fits(b, now),
            "Authorization exceeds the mandate",
        )
        b.begin_payment(refreshed, o.nonce(), now)
        job = b.selected(o.job)
        job.payment_start_block = block
        job.payment_valid_after = int(now.timestamp()) - 10
        job.payment_valid_before = int(now.timestamp()) + WINDOW

    # Commit first. Any error beyond this point must go to reconciliation.
    with store.connect() as db:
        stored = store.consume(db, tenant, purse, lease, intent)
    valid = stored.selected(o.job).payment_valid_before
    assert valid is not None
    auth = o.authorization(valid - WINDOW)
    try:
        data = o.payload(auth, authorize(payment_message(auth)))
        o.verify(data, int(time.time()))
        with store.connect() as db:
            before = store.load(db, tenant, purse)
        require(
            before.status == "active" and before.version == stored.version,
            "Policy changed while signing",
        )
    except Exception:
        # The signed header has never left this process.
        with store.connect() as db:
            store.update(
                db,
                tenant,
                purse,
                lambda b, _: b.unpaid(o.job, o.nonce(), expired=False),
            )
        raise
    res = await http.post(
        o.resource()["url"],
        json=body(o),
        headers={"PAYMENT-SIGNATURE": pack(data)},
        timeout=170,
    )
    require(
        res.status_code == 202 and res.json()["job"] == str(o.job),
        "Check the original order. No automatic retry.",
    )


async def reconcile(
    http: httpx.AsyncClient, tenant: str, purse: UUID, lease: Lease, o: Order
) -> Book:
    with store.connect() as db:
        b = store.load(db, tenant, purse)
    bind(o, b, lease)
    j = b.selected(o.job)
    block = j.payment_start_block
    if lease[1] != "payment_pending" or block is None or j.payment_nonce != o.nonce():
        raise ValueError("No matching payment intent")
    try:
        tx = await orders.locate(http, o, block)
    except receipts.Pending:
        # A missing log alone is inconclusive. Require the token itself to report
        # an unused authorization in a finalized block after the deadline.
        valid = j.payment_valid_before
        if (
            valid is None
            or time.time() < valid
            or not await expired_unused(http, o, valid)
        ):
            raise
        with store.connect() as db:
            return store.consume(
                db,
                tenant,
                purse,
                lease,
                lambda book, _: book.unpaid(o.job, o.nonce(), expired=True),
            )
    # Count a verified payment even if the seller is entirely unreachable.
    return await worker.observe(http, tenant, purse, lease, tx)


async def retrieve(http: httpx.AsyncClient, o: Order, authenticate: Sign) -> Json:
    """The recovery client has no payment header, fallback or seller-chosen signable text."""
    endpoint = f"{SERVICE}/lookup/{o.job}"
    challenge = await http.post(endpoint + "/challenge")
    require(
        challenge.status_code == 200,
        "Cannot authenticate this order. No payment attempted.",
    )
    token = challenge.json()["token"]
    require(
        isinstance(token, str) and re.fullmatch("[0-9a-f]{64}", token),
        "Invalid lookup challenge",
    )
    message = recovery_message(o, token)
    signature = authenticate(message)
    require(signer(message, signature) == o.payer, "Wrong buyer")
    response = await http.post(endpoint, json={"token": token, "signature": signature})
    if response.status_code == 202:
        raise receipts.Pending(
            "The order is waiting for finality. No new payment attempted."
        )
    require(response.status_code == 200, "Order unavailable. No new payment attempted.")
    result: Json = response.json()
    require(
        result["status"] == "confirmed"
        and result["job"] == str(o.job)
        and result["nonce"] == o.nonce(),
        "Wrong order",
    )
    return result


async def deliver(
    http: httpx.AsyncClient,
    tenant: str,
    purse: UUID,
    lease: Lease,
    o: Order,
    authenticate: Sign,
) -> Timeline:
    with store.connect() as db:
        b = store.load(db, tenant, purse)
    bind(o, b, lease)
    require(
        lease[1] == "paid" and b.selected(o.job).payment_nonce == o.nonce(),
        "Order unpaid",
    )
    data = await retrieve(http, o, authenticate)
    require(data["transaction"] == b.selected(o.job).settlement, "Settlement mismatch")
    report = Timeline.model_validate(data["report"])
    report.validate_delivery(o.question, data["digest"])
    # Verify the domain claim using fresh public reads before accepting delivery.
    check = await investigate(Archive(), http, o.question)

    require(
        check.content_digest() == report.content_digest(),
        "Independent verification disagrees",
    )
    with store.connect() as db, db.transaction():
        store.consume(
            db,
            tenant,
            purse,
            lease,
            lambda book, _: book.delivered(o.job, report.digest()),
        )
        db.execute(
            "INSERT INTO deliveries(purse,job,digest,report) VALUES (%s,%s,%s,%s)",
            (purse, o.job, report.digest(), Jsonb(report.model_dump(mode="json"))),
        )
    return report


async def expired_unused(http: httpx.AsyncClient, o: Order, expiry: int) -> bool:
    return await nonce_unused(http, o, expiry, finalized=True)


async def nonce_unused(
    http: httpx.AsyncClient, o: Order, expiry: int, *, finalized: bool
) -> bool:
    require(
        int(await receipts.rpc(http, receipts.BASE, "eth_chainId", []), 16) == 84532,
        "Wrong network",
    )
    head = await receipts.rpc(
        http,
        receipts.BASE,
        "eth_getBlockByNumber",
        ["finalized" if finalized else "latest", False],
    )
    if int(head["timestamp"], 16) < expiry:
        return False
    args = (
        keccak(b"authorizationState(address,bytes32)")[:4]
        + receipts.word(o.payer)
        + receipts.raw(o.nonce())
    )
    used = await receipts.rpc(
        http,
        receipts.BASE,
        "eth_call",
        [{"to": BASE_USDC, "data": "0x" + args.hex()}, head["number"]],
    )
    canonical = await receipts.rpc(
        http, receipts.BASE, "eth_getBlockByNumber", [head["number"], False]
    )
    return bool(canonical["hash"] == head["hash"] and receipts.raw(used) == bytes(32))


async def prior_result(
    http: httpx.AsyncClient,
    tenant: str,
    requested: Order,
    prior: PriorOrder,
    authenticate: Sign,
) -> Timeline:
    """Find the original terms in this buyer's own history, even after a price change."""
    with store.connect() as db:
        row = db.execute(
            """SELECT id,book FROM purses WHERE tenant=%s AND NOT preview
        AND book->'policy'->>'recipient'=%s""",
            (tenant, requested.payer),
        ).fetchone()
    if not row:
        raise LookupError("No matching local order")
    purse = UUID(str(row[0]))
    book = Book.model_validate(row[1])
    job = book.selected(prior.job)
    original = Order(
        job=job.bid.job,
        question=requested.question,
        payer=requested.payer,
        seller=requested.seller,
        price=job.bid.price_micro,
    )
    require(
        job.bid.scope == original.question.scope()
        and job.bid.seller == original.seller
        and original.nonce() == job.payment_nonce,
        "Unrelated order",
    )
    if job.stage == "delivered":
        data = await retrieve(http, original, authenticate)
        require(
            data["digest"] == job.digest and data["transaction"] == job.settlement,
            "Order changed",
        )
        report = Timeline.model_validate(data["report"])
        report.validate_delivery(original.question, data["digest"])
        return report
    if job.stage == "paid":
        with store.connect() as db:
            lease = store.claim(db, tenant, purse, job=prior.job)
        if lease:
            return await deliver(http, tenant, purse, lease, original, authenticate)
    raise receipts.Pending("Allow the original payment to reconcile before retrieval")
