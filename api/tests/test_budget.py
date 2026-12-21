import base64
import os
import secrets
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest

from taskpurse import store
from taskpurse.budget import Bid, Book, Job, Policy

seller = "0x" + "21" * 20


def scenario():
    expiry = datetime.now(UTC) + timedelta(minutes=5)
    p = Policy(
        treasury=base64.b32encode(secrets.token_bytes(35)).decode(),
        agent="nightshift",
        recipient="0x" + secrets.token_hex(20),
        seller=seller,
        stellar_units=13000007,
        floor_units=4000000,
        base_micro=100000,
        period_micro=2000000,
        per_job_micro=800000,
        max_fee_micro=60000,
        max_fee_bps=1200,
        expires=expiry,
    )
    bids = [
        Bid(
            job=uuid4(),
            scope=scope,
            priority=prio,
            seller=seller,
            price_micro=600000,
            fee_micro=50000,
            route="forward",
            expires=expiry,
        )
        for scope, prio in [("one", 10), ("two", 20)]
    ]
    return p, bids


def book_for(policy, bids):
    b = Book(policy=policy, jobs=[Job(bid=bid) for bid in bids])
    b.allocate(datetime.now(UTC))
    return b


def test_floor_independent_of_arrival():
    p, bids = scenario()
    for bid in bids:
        assert book_for(p, [bid]).jobs[0].stage == "reserved"
    # Both charges fit raw cash and allowance. Only the 0.4 reserve blocks the second.
    without_floor = book_for(p.model_copy(update={"floor_units": 0}), bids)
    assert len(without_floor.allocated) == 2 and without_floor.free_source == 1000007
    for order in [bids, list(reversed(bids))]:
        b = book_for(p, order)
        assert [x.bid.scope for x in b.allocated] == ["two"]
        assert b.free_source == 7500007 and b.free_base == 0 and b.remaining == 1350000
        assert b.selected(bids[0].job).reason == "Protected reserve"
        assert b.selected(bids[1].job).source_units == 5500000
        b.control("pause")
        assert b.free_source == p.stellar_units and b.free_base == p.base_micro
        b.control("resume")
        assert b.jobs[1].stage != "reserved"


def test_terms_and_direct_gas():
    p, bids = scenario()
    b = book_for(p, bids)
    high = bids[1]
    with pytest.raises(ValueError, match="changed"):
        b.begin_burn(
            high.model_copy(update={"price_micro": 500000}), "tx", datetime.now(UTC)
        )
    with pytest.raises(ValueError, match="expired"):
        b.begin_burn(high, "tx", high.expires)
    direct = high.model_copy(update={"route": "direct", "fee_micro": 0})
    assert "gas budget" in book_for(p, [direct]).jobs[0].reason
    assert (
        book_for(p, [direct.model_copy(update={"gas_reserved": True})]).jobs[0].stage
        == "reserved"
    )
    assert (
        book_for(p.model_copy(update={"base_micro": 700000}), [high])
        .jobs[0]
        .source_units
        == 0
    )
    assert (
        book_for(p.model_copy(update={"max_fee_micro": 1}), bids).jobs[0].reason
        == "Fee limit"
    )


def test_revoke_during_transfer_keeps_claim_and_stops_payment():
    p, bids = scenario()
    b = book_for(p, bids)
    high = bids[1]
    now = datetime.now(UTC)
    b.begin_burn(high, "burn", now)
    b.control("revoke")
    b.burned(high.job, "burn", "message")
    b.minted(high.job, "message", "tx", 500000, "nonce")
    with pytest.raises(ValueError):
        b.begin_payment(high, "nonce", now)
    with pytest.raises(ValueError):
        b.control("resume")
    assert b.free_source == 7500007
    assert b.free_base == 0


database = pytest.mark.skipif(
    os.environ.get("TEST_POSTGRES") != "1", reason="isolated local PostgreSQL opt-in"
)


@database
def test_database_in_deep_checkout(tmp_path, monkeypatch):
    root = tmp_path / ("nested" * 20)
    (root / ".local").mkdir(parents=True)
    socket_dir = Path(store.__file__).resolve().parents[2] / ".local" / "pg"
    (root / ".local" / "pg").symlink_to(socket_dir, target_is_directory=True)
    monkeypatch.setattr(store, "__file__", str(root / "api/taskpurse/store.py"))
    with store.connect() as db:
        assert db.execute("SELECT current_database()").fetchone() == ("taskpurse",)


@database
def test_crash_and_concurrent_claims():
    p, bids = scenario()
    name = str(uuid4())
    key = uuid4()
    high = bids[1]
    with store.connect() as db:
        store.migrate(db)
        id = store.create(db, name, key, p, bids, preview=False)
        assert id == store.create(db, name, key, p, bids, preview=False)
        with pytest.raises(LookupError):
            store.load(db, "other", id)

    def worker(_):
        with store.connect() as db:
            store.allocate(db, name, id)
            return store.claim(db, name, id)

    with ThreadPoolExecutor(max_workers=8) as threads:
        claims = [c for c in threads.map(worker, range(8)) if c]
    assert len(claims) == 1 and claims[0][:2] == (high.job, "reserved")
    stale = claims[0]
    with store.connect() as db:
        db.execute(
            "UPDATE outbox SET until=clock_timestamp()-interval '1 second' WHERE purse=%s",
            (id,),
        )
        lease = store.claim(db, name, id)
        assert lease and lease[2] != stale[2]
        with pytest.raises(ValueError, match="Stale"):
            store.consume(
                db, name, id, stale, lambda b, t: b.begin_burn(high, "burn", t)
            )
        burn = str(uuid4())
        store.consume(db, name, id, lease, lambda b, t: b.begin_burn(high, burn, t))

    message = str(uuid4())
    with store.connect() as db:
        current = store.claim(db, name, id)
        assert current[:2] == (high.job, "burn_pending")
        store.consume(
            db, name, id, current, lambda b, t: b.burned(high.job, burn, message)
        )

    # Crash after a remote credit but before its matching proof was recorded.
    with store.connect() as db:
        b = store.allocate(db, name, id)
        assert b.free_base == 0 and b.free_source == 7500007
        assert b.selected(bids[0].job).stage == "declined"
        mint = str(uuid4())
        nonce = str(uuid4())
        lease = store.claim(db, name, id)
        assert lease[:2] == (high.job, "mint_pending")
        with pytest.raises(ValueError, match="Mint"):
            store.consume(
                db,
                name,
                id,
                lease,
                lambda b, t: b.minted(high.job, message, mint, 499999, nonce),
            )
        store.consume(
            db,
            name,
            id,
            lease,
            lambda b, t: b.minted(high.job, message, mint, 500000, nonce),
        )
        with pytest.raises(ValueError, match="Stale"):
            store.consume(
                db,
                name,
                id,
                lease,
                lambda b, t: b.minted(high.job, message, mint, 500000, nonce),
            )
        store.consume(
            db,
            name,
            id,
            store.claim(db, name, id),
            lambda b, t: b.begin_payment(high, nonce, t),
        )
        store.consume(
            db,
            name,
            id,
            store.claim(db, name, id),
            lambda b, t: b.settled(high.job, nonce, str(uuid4())),
        )

    with store.connect() as db:
        b = store.load(db, name, id)
        assert b.selected(high.job).reason == "Payment confirmed, answer missing"
        with pytest.raises(ValueError, match="Payment unavailable"):
            b.begin_payment(high, "new", datetime.now(UTC))
        lease = store.claim(db, name, id)
        assert lease[:2] == (high.job, "paid")
        store.consume(db, name, id, lease, lambda b, t: b.delivered(high.job, "a" * 64))
        assert store.claim(db, name, id) is None
        events = db.execute(
            "SELECT kind FROM purse_events WHERE purse=%s AND job=%s ORDER BY seq",
            (id, high.job),
        ).fetchall()
        assert [r[0] for r in events] == [
            "reserved",
            "burn_pending",
            "mint_pending",
            "funded",
            "payment_pending",
            "paid",
            "delivered",
        ]


@database
def test_preview_has_no_outbox_or_dispatch():
    p, bids = scenario()
    with store.connect() as db:
        store.migrate(db)
        id = store.create(db, "operator", uuid4(), p, bids, preview=True)
        store.allocate(db, "operator", id)
        assert store.claim(db, "operator", id) is None
        with pytest.raises(ValueError, match="Previews"):
            store.update(
                db, "operator", id, lambda b, t: b.begin_burn(bids[1], "tx", t)
            )


@database
def test_tabs_are_isolated_and_history_is_read_only():
    from fastapi.testclient import TestClient

    from taskpurse.main import app

    data = {
        "stellar_micro": 1000000,
        "base_micro": 1200000,
        "floor_micro": 400000,
        "price_micro": 600000,
        "cap_micro": 800000,
        "first": "fixed",
        "max_fee_micro": 60000,
        "max_fee_bps": 1200,
    }
    with store.connect() as db:
        store.migrate(db)
    with TestClient(app) as client:
        assert client.get("/v1/previews/latest").status_code == 404
        assert client.post("/v1/previews", json=data).status_code == 403
        result = client.post(
            "/v1/previews", json=data, headers={"X-TaskPurse": "preview"}
        )
        assert result.status_code == 201
        assert result.json()["remaining_stellar_units"] == 10000000
        assert result.json()["remaining_base_micro"] == 0
        assert client.get("/v1/previews/latest").json() == result.json()
        client.cookies.clear()
        assert client.get("/v1/previews/latest").status_code == 404


def test_expired_hold_reranks_only_unsent_jobs():
    p, (low, high) = scenario()
    now = datetime.now(UTC)
    high = high.model_copy(update={"expires": now + timedelta(seconds=20)})
    b = book_for(p, [high, low])
    b.allocate(now + timedelta(seconds=21))
    assert b.selected(high.job).stage == "canceled"
    assert b.selected(low.job).stage == "reserved"
    assert b.free_source == 7500007 and b.free_base == 0
    b = book_for(p, [high, low])
    b.begin_burn(high, "tx", now)
    b.allocate(now + timedelta(seconds=21))
    assert b.selected(high.job).stage == "burn_pending"
    assert b.selected(low.job).stage == "declined"


def test_renewed_offer_after_smaller_fee_and_surplus():
    p, bids = scenario()
    b = book_for(p, bids)
    j = b.allocated[0]
    now = datetime.now(UTC)
    b.begin_burn(j.bid, "tx", now)
    b.burned(j.bid.job, "tx", "message")
    b.minted(j.bid.job, "message", "mint", 500001, "n")
    assert j.surplus_micro == 1 and j.cost == 649999
    assert b.free_base == 0 and b.free_source == 7500007
    renew = j.bid.model_copy(
        update={"fee_micro": 0, "expires": now + timedelta(seconds=30)}
    )
    with pytest.raises(ValueError, match="Quote changed"):
        b.begin_payment(renew.model_copy(update={"seller": p.recipient}), "auth", now)
    b.begin_payment(renew, "auth", now)
    assert j.stage == "payment_pending" and j.fee_micro == 50000


@database
def test_pause_restart_and_delayed_mint_is_held():
    p, bids = scenario()
    tenant = str(uuid4())
    high = bids[1]
    burn, msg, mint, nonce = [str(uuid4()) for _ in range(4)]
    with store.connect() as db:
        store.migrate(db)
        key = store.create(db, tenant, uuid4(), p, bids, preview=False)
        store.allocate(db, tenant, key)
        store.consume(
            db,
            tenant,
            key,
            store.claim(db, tenant, key),
            lambda b, t: b.begin_burn(high, burn, t),
        )
        store.update(db, tenant, key, lambda b, t: b.control("pause"))
    with store.connect() as db:
        store.consume(
            db,
            tenant,
            key,
            store.claim(db, tenant, key),
            lambda b, t: b.burned(high.job, burn, msg),
        )
        lease = store.claim(db, tenant, key)

        def settle(b, t):
            b.minted(high.job, msg, mint, 500001, nonce)

        store.consume(db, tenant, key, lease, settle)
        with pytest.raises(ValueError, match="Stale"):
            store.consume(db, tenant, key, lease, settle)
        b = store.update(db, tenant, key, lambda b, t: b.control("resume"))
        assert b.selected(high.job).stage == "held" and b.free_source == 7500007
        assert store.claim(db, tenant, key) is None
        assert (
            db.execute(
                "SELECT count(*) FROM redeemed WHERE purse=%s", (key,)
            ).fetchone()[0]
            == 1
        )


def test_preview_client_contract():
    from taskpurse.main import app

    paths = app.openapi()["paths"]
    post = paths["/v1/previews"]["post"]
    header = next(h for h in post["parameters"] if h["name"] == "X-TaskPurse")
    assert header["required"] and header["in"] == "header"
    assert header["schema"]["enum"] == ["preview"]
    assert "403" in post["responses"]
    assert "404" in paths["/v1/previews/latest"]["get"]["responses"]
