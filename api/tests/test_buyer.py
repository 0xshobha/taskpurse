"""Exercise the buyer and seller in separate app lifetimes using only local fixtures."""

import os
from uuid import uuid4

import httpx
import pytest
from test_budget import scenario
from test_seller import payment_receipt, quote, sign

from taskpurse import buyer, orders, receipts, seller, store
from taskpurse.archive import Archive
from taskpurse.ledger import Gap


@pytest.mark.skipif(
    os.getenv("TEST_POSTGRES") != "1", reason="requires isolated database"
)
async def test_recover_without_buyer_acknowledgment(monkeypatch):
    o, key, result, _ = quote(monkeypatch)
    p, bids = scenario()
    p = p.model_copy(update={"recipient": o.payer, "seller": o.seller})
    high = bids[1].model_copy(update={"job": o.job, "scope": o.question.scope()})
    tenant = str(uuid4())
    burn, message, mint, nonce = [str(uuid4()) for _ in range(4)]
    tx = "0x" + os.urandom(32).hex()
    with store.connect() as db:
        store.migrate(db)
        id = store.create(db, tenant, uuid4(), p, [bids[0], high], preview=False)
        store.allocate(db, tenant, id)
        store.consume(
            db,
            tenant,
            id,
            store.claim(db, tenant, id),
            lambda b, t: b.begin_burn(high, burn, t),
        )
        store.consume(
            db,
            tenant,
            id,
            store.claim(db, tenant, id),
            lambda b, t: b.burned(o.job, burn, message),
        )
        store.consume(
            db,
            tenant,
            id,
            store.claim(db, tenant, id),
            lambda b, t: b.minted(o.job, message, mint, 500000, nonce),
        )
        lease = store.claim(db, tenant, id)
    history = []

    async def rpc(http, base, method, args):
        if method == "eth_chainId":
            return hex(84532)
        if method == "eth_call":
            return "0x" + o.price.to_bytes(32).hex()
        if method == "eth_getBlockByNumber":
            return {"number": "0xc"}
        if method == "eth_blockNumber":
            return "0xb"
        assert method == "eth_getLogs" and args[0]["topics"][2] == o.nonce()
        return [{"transactionHash": tx}]

    async def finalized(http, candidate):
        assert candidate == tx
        return payment_receipt(o, tx)

    async def facilitate(req):
        history.append(req.url.path.rsplit("/", 1)[-1])
        if history[-1] == "verify":
            return httpx.Response(200, json={"payer": o.payer, "isValid": True})
        assert orders.load(o.job).digest == result.digest()
        raise httpx.ReadTimeout("dropped facilitator response")

    async def assemble(*args):
        return result

    monkeypatch.setattr(receipts, "rpc", rpc)
    monkeypatch.setattr(receipts, "base_receipt", finalized)
    monkeypatch.setattr(seller, "investigate", assemble)
    monkeypatch.setattr(buyer, "investigate", assemble)
    monkeypatch.setenv("TASKPURSE_SETTLEMENT", "base-sepolia")
    app = seller.app
    transport = httpx.ASGITransport(app=app)
    consent = []

    def authorize(message):
        assert message.version == b"\x01"
        consent.append("pay")
        return sign(key, message)

    def authenticate(message):
        assert message.version == b"E"
        consent.append("read")
        return sign(key, message)

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(facilitate)
    ) as facilitator:
        app.state.http = facilitator
        app.state.archive = Archive()
        async with httpx.AsyncClient(transport=transport) as h:
            await buyer.purchase(h, tenant, id, lease, o, authorize)
            with pytest.raises(Gap):
                await buyer.purchase(h, tenant, id, lease, o, authorize)
    with store.connect() as db:
        job = store.load(db, tenant, id).selected(o.job)
        assert job.stage == "payment_pending" and job.payment_nonce == o.nonce()
        assert job.payment_valid_before - job.payment_valid_after == 190
        lease = store.claim(db, tenant, id)

    # Buyer can count the finalized payment even without the seller.
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(503))
    ) as offline:
        b = await buyer.reconcile(offline, tenant, id, lease, o)
        assert b.selected(o.job).stage == "paid"
        assert b.selected(bids[0].job).stage == "declined"
        assert b.free_source == 7500007 and b.free_base == 0
        with store.connect() as db:
            lease = store.claim(db, tenant, id)
        with pytest.raises(Gap):
            await buyer.deliver(offline, tenant, id, lease, o, authenticate)
    # A fresh application and empty cache can return only the existing order.
    monkeypatch.delenv("TASKPURSE_SETTLEMENT")
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app)) as cold:
            assert (
                await buyer.deliver(cold, tenant, id, lease, o, authenticate) == result
            )
            monkeypatch.setenv("TASKPURSE_PRICE_MICRO", "700000")
            later = o.model_copy(update={"price": 700000, "job": uuid4()})
            with pytest.raises(buyer.PriorOrder) as prior:
                await buyer.quote(cold, later)
            assert prior.value.job == o.job
            with pytest.raises(LookupError):
                await buyer.prior_result(
                    cold, "not-this-tenant", later, prior.value, authenticate
                )
            assert (
                await buyer.prior_result(cold, tenant, later, prior.value, authenticate)
                == result
            )
    with store.connect() as db:
        assert store.load(db, tenant, id).selected(o.job).stage == "delivered"
        assert store.claim(db, tenant, id) is None
        assert (
            db.execute(
                "SELECT digest FROM deliveries WHERE purse=%s", (id,)
            ).fetchone()[0]
            == result.digest()
        )
    assert history == ["verify", "settle"] and consent == ["pay", "read", "read"]


@pytest.mark.skipif(
    os.getenv("TEST_POSTGRES") != "1", reason="requires local PostgreSQL"
)
@pytest.mark.parametrize("cancel", [True, False])
async def test_canceled_or_expired_job_is_not_rebilled(monkeypatch, cancel):
    o, key, _, _ = quote(monkeypatch)
    p, bids = scenario()
    p = p.model_copy(
        update={"recipient": o.payer, "seller": o.seller, "base_micro": o.price}
    )
    bid = bids[0].model_copy(update={"job": o.job, "scope": o.question.scope()})
    tenant = str(uuid4())
    with store.connect() as db:
        store.migrate(db)
        purse = store.create(db, tenant, uuid4(), p, [bid], preview=False)
        store.allocate(db, tenant, purse)
        lease = store.claim(db, tenant, purse)
    finalized = [False]

    async def rpc(http, base, method, args):
        if method == "eth_chainId":
            return hex(84532)
        if method == "eth_call":
            return (
                "0x"
                + (
                    bytes(32)
                    if args[0]["data"].endswith(o.nonce()[2:])
                    else o.price.to_bytes(32)
                ).hex()
            )
        if method == "eth_getBlockByNumber":
            return {
                "number": "0xa",
                "hash": "block",
                "timestamp": "0xfffffff0" if finalized[0] else "0x0",
            }
        if method == "eth_blockNumber":
            return "0x8"
        assert method == "eth_getLogs"
        return []

    async def price(*_):
        return True

    monkeypatch.setattr(buyer, "quote", price)
    monkeypatch.setattr(receipts, "rpc", rpc)

    def consent(message):
        if cancel:
            raise ValueError("Local cancellation")
        return sign(key, message)

    sent = []

    def declined(req):
        sent.append(req.url.path)
        return httpx.Response(409)

    async with httpx.AsyncClient(transport=httpx.MockTransport(declined)) as h:
        with pytest.raises(ValueError):
            await buyer.purchase(h, tenant, purse, lease, o, consent)
        if not cancel:
            with store.connect() as db:
                b = store.load(db, tenant, purse)
                assert b.free_base == 0
                lease = store.claim(db, tenant, purse, job=o.job)
            monkeypatch.setattr(
                buyer, "time", type("Clock", (), {"time": lambda: 4294967290})
            )
            with pytest.raises(receipts.Pending):
                await buyer.reconcile(h, tenant, purse, lease, o)
            finalized[0] = True
            await buyer.reconcile(h, tenant, purse, lease, o)
    with store.connect() as db:
        b = store.load(db, tenant, purse)
        assert b.selected(o.job).stage == "canceled"
        assert b.free_base == o.price and store.claim(db, tenant, purse) is None
    assert len(sent) == (0 if cancel else 1)


@pytest.mark.parametrize("head", [1345, 2300])
async def test_scan_respects_base_range_and_finality(monkeypatch, head):
    order, *_ = quote(monkeypatch)
    ranges = []
    tx = "0x" + "12" * 32

    async def rpc(http, base, method, args):
        if method == "eth_getBlockByNumber":
            assert args == ["finalized", False]
            return {"number": hex(head)}
        assert method == "eth_getLogs"
        (query,) = args
        assert (
            query["address"] == orders.BASE_USDC and query["topics"][2] == order.nonce()
        )
        lo, hi = (int(query[field], 16) for field in ("fromBlock", "toBlock"))
        assert lo <= hi <= min(head, lo + 199)
        ranges.append((lo, hi))
        return [{"transactionHash": tx}] if lo <= 1375 <= hi else []

    monkeypatch.setattr(receipts, "rpc", rpc)
    async with httpx.AsyncClient() as http:
        if head < 1375:
            with pytest.raises(receipts.Pending):
                await orders.locate(http, order, 500)
        else:
            assert await orders.locate(http, order, 500) == tx
    assert ranges == [
        (500, 699),
        (700, 899),
        (900, 1099),
        (1100, 1299),
        (1300, min(1499, head)),
    ]
