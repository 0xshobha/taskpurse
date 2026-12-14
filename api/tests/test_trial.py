"""Full cold restart with synthetic ledger events, local-only signatures and PostgreSQL."""

import os
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from stellar_sdk import Account, Keypair
from test_receipts import sample
from test_seller import payment_receipt, quote, sign

from taskpurse import buyer, receipts, seller, store, testnet, trial, worker
from taskpurse.ledger import Gap

pytestmark = pytest.mark.skipif(
    os.getenv("TEST_POSTGRES") != "1", reason="isolated PostgreSQL only"
)


@pytest.fixture
def stack(monkeypatch):
    order, key, result, _ = quote(monkeypatch)
    owner, agent = Keypair.random(), Keypair.random()
    salt = os.urandom(32).hex()
    profile = testnet.Profile(
        owner=owner.public_key,
        agent=agent.public_key,
        treasury=testnet.contract_id(owner.public_key, salt),
        salt=salt,
        buyer=order.payer,
        seller=order.seller,
    )
    run = uuid4()

    def cold():
        return trial.Trial(profile, run, b"test bytes")

    with store.connect() as db:
        store.migrate(db)
    local = "TaskPurse isolated test " + str(run)
    monkeypatch.setattr(testnet, "PASSPHRASE", local)
    monkeypatch.setattr(
        testnet,
        "questions",
        lambda: [
            order.question,
            order.question.model_copy(update={"pool": "yieldblox"}),
        ],
    )
    monkeypatch.setattr(testnet, "minimum_fee", lambda *_: 0)
    monkeypatch.setattr(testnet, "verify_state", lambda *_, **kw: None)
    sent = []
    chain = SimpleNamespace(
        get_network=lambda: SimpleNamespace(passphrase=local),
        load_account=lambda address: Account(address, len(sent) + 1),
        prepare_transaction=lambda tx: tx,
    )

    def send(tx):
        assert tx.network_passphrase == local
        identifier = tx.hash_hex()
        # Observe from another connection before the simulated network can answer.
        assert identifier in cold().status()["intent_hashes"].values()
        sent.append(identifier)
        if len(sent) == 5:
            raise httpx.ReadTimeout("dropped dispatch acknowledgement")
        return SimpleNamespace(
            hash=identifier, status=trial.SendTransactionStatus.PENDING
        )

    chain.send_transaction = send

    def approve(role, tx):
        assert tx.network_passphrase == local
        assert role == ("tp-owner" if len(sent) < 4 else "tp-agent")
        tx.sign(owner if role == "tp-owner" else agent)
        return tx

    async def source(http, tx):
        assert tx == sent[-1]
        return {"status": "SUCCESS"}

    monkeypatch.setattr(trial, "SorobanServer", lambda _: chain)
    monkeypatch.setattr(receipts, "source", source)
    return cold, key, result, chain, approve, sent


async def test_wrong_step_network_or_oversize_fee_never_reaches_wallet(stack):
    cold, _, _, chain, approve, sent = stack

    def refuse(*_):
        raise AssertionError("unexpected signature")

    async with httpx.AsyncClient(transport=httpx.MockTransport(refuse)) as h:
        with pytest.raises(Gap, match="Wrong step"):
            await cold().submit(h, "deploy", refuse)
        net = chain.get_network
        chain.get_network = lambda: SimpleNamespace(passphrase="unknown")
        with pytest.raises(Gap, match="Wrong Stellar network"):
            await cold().submit(h, "trust", refuse)
        chain.get_network = net
        await cold().submit(h, "trust", approve)
        assert cold().status()["next"] == "observe"
        with pytest.raises(Gap, match="Observe"):
            await cold().submit(h, "upload", refuse)
        await cold().advance(h, "observe")

        def inflated(tx):
            tx.transaction.fee = trial.MAX_STROOPS
            return tx

        chain.prepare_transaction = inflated
        with pytest.raises(Gap, match="fee cap"):
            await cold().submit(h, "upload", refuse)
        assert len(sent) == 1 and cold().status()["next"] == "upload"
        with pytest.raises(Gap, match="Wrong run"):
            trial.Trial(cold().profile, uuid4(), cold().wasm).status()
        with pytest.raises(Gap, match="Wrong run"):
            trial.Trial(cold().profile, cold().run, b"different").status()


@pytest.mark.parametrize(
    ("late", "abort"), [(True, False), (False, False), (False, True)]
)
async def test_two_jobs_single_dispatch_then_recover_after_timeout(
    stack, monkeypatch, late, abort
):
    cold, key, result, _, approve, sent = stack
    o = cold().orders[0]
    monkeypatch.setenv("TASKPURSE_SETTLEMENT", "base-sepolia")
    facilitator = []
    payment_id = "0x" + os.urandom(32).hex()
    minted = False

    async def rpc(http, base, method, args):
        if method == "eth_chainId":
            return hex(84532)
        if method == "eth_call":
            return "0x" + (o.price if minted else 0).to_bytes(32).hex()
        if method == "eth_blockNumber":
            return "0x10"
        if method == "eth_getBlockByNumber":
            return {"number": "0x20"}
        assert method == "eth_getLogs" and args[0]["topics"][-1] == o.nonce()
        return [{"transactionHash": payment_id}]

    async def finalized(http, tx):
        assert tx == payment_id
        return payment_receipt(o, tx)

    async def responder(request):
        if str(request.url) == trial.FEE_URL:
            return httpx.Response(
                200,
                json=[
                    {
                        "finalityThreshold": 2000,
                        "minimumFee": 0,
                        "forwardFee": {"medium": 50000},
                    }
                ],
            )
        facilitator.append(request.url.path.split("/")[-1])
        if facilitator[-1] == "verify":
            return httpx.Response(200, json={"payer": o.payer, "isValid": True})
        assert facilitator[-1] == "settle"
        raise httpx.ReadTimeout("lost payment response")

    async def report(*_):
        return result

    monkeypatch.setattr(receipts, "rpc", rpc)
    monkeypatch.setattr(receipts, "base_receipt", finalized)
    monkeypatch.setattr(seller, "investigate", report)
    monkeypatch.setattr(buyer, "investigate", report)
    app = seller.app

    def cli():
        return httpx.AsyncClient(
            transport=httpx.MockTransport(responder),
            mounts={"http://127.0.0.1:8133": httpx.ASGITransport(app=app)},
        )

    async with app.router.lifespan_context(app), cli() as h:
        app.state.http = h
        for action in trial.STEPS[:4]:
            await cold().submit(h, action, approve)
            assert cold().status()["outcomes"][action] == "pending"
            await cold().advance(h, "observe")
            assert cold().status()["outcomes"][action] == "confirmed"

        def cancel(role, tx):
            assert role == "tp-agent"
            raise ValueError("Signature canceled")

        with pytest.raises(ValueError, match="Signature canceled"):
            await cold().submit(h, "dispatch", cancel)
        with (
            store.connect() as db,
            pytest.raises(LookupError, match="No dispatch intent"),
        ):
            cold().purse(db)
        assert len(sent) == 4 and cold().status()["next"] == "dispatch"
        with pytest.raises(httpx.ReadTimeout):
            await cold().submit(h, "dispatch", approve)
        with pytest.raises(Gap, match="Wrong step"):
            await cold().submit(h, "dispatch", approve)
        assert len(set(sent)) == len(sent) == 5
        state = cold().status()
        assert state["next"] == "observe" and state["jobs"][1]["state"] == "declined"
        assert state["remaining_stellar_units"] is None
        assert state["projected_remaining_stellar_units"] == 4500000
        tx, a, r = sample(cold().profile.treasury, o.payer, o.price, os.urandom(32))
        tx["txHash"] = sent[-1]
        r["transactionHash"] = "0x" + os.urandom(32).hex()
        for log in r["logs"]:
            log["transactionHash"] = r["transactionHash"]
        tx["resultMetaJson"]["v4"]["operations"][0]["events"].append(
            {
                "type": "contract",
                "contract_id": cold().profile.treasury,
                "body": {
                    "v0": {
                        "topics": [
                            {"symbol": "dispatched"},
                            {"bytes": worker.job_key(o.job).hex()},
                        ],
                        "data": {
                            "map": [
                                {"key": {"symbol": k}, "val": v}
                                for k, v in {
                                    "gross": {"i128": "6500000"},
                                    "max_fee": {"i128": "500000"},
                                    "version": {"u32": 1},
                                    "remaining": {"i128": "4500000"},
                                }.items()
                            ]
                        },
                    }
                },
            }
        )

        async def fetch(http, burn):
            assert burn == sent[-1]
            return tx

        async def destination(http, snapshot):
            if not minted:
                raise receipts.Pending()
            return receipts.reconcile(snapshot, a, r)

        monkeypatch.setattr(receipts, "source", fetch)
        monkeypatch.setattr(receipts, "destination", destination)
        await cold().advance(h, "observe")
        monkeypatch.setattr(receipts, "source", None)
        with pytest.raises(receipts.Pending):
            await cold().advance(h, "observe")
        with pytest.raises(Gap):
            await cold().advance(
                h, "purchase", lambda _: pytest.fail("early signature")
            )
        # Simulate expiry of a crashed worker's lease.
        with store.connect() as db:
            db.execute(
                "UPDATE outbox SET until=now() WHERE purse=%s AND NOT done",
                (cold().purse(db),),
            )
        minted = True
        if late:
            monkeypatch.setattr(buyer, "WINDOW", 7200)
        await cold().advance(h, "observe")
        if late:
            credit = cold().status()
            assert credit["next"] is None and credit["jobs"][0]["state"] == "held"
            assert (
                credit["jobs"][0]["minted_micro"] == 600000
                and credit["jobs"][0]["paid_micro"] == 0
            )
            assert not facilitator and len(sent) == 5
            return
        assert cold().status()["next"] == "purchase"
        if abort:

            def local_failure(_):
                raise ValueError("No local signature")

            with pytest.raises(ValueError, match="No local"):
                await cold().advance(h, "purchase", local_failure)
            assert cold().status()["next"] is None and not facilitator
            with pytest.raises(ValueError, match="No eligible"):
                await cold().resume_unsent(h)
            with store.connect() as db:
                store.update(
                    db,
                    cold().tenant,
                    cold().purse(db),
                    lambda b, t: setattr(
                        b.selected(o.job),
                        "payment_valid_before",
                        int(t.timestamp()) - 1,
                    ),
                )

            async def used(*args, **kwargs):
                return False

            async def unused(client, order, expiry, *, finalized):
                assert order == o and not finalized
                return True

            with monkeypatch.context() as temp:
                temp.setattr(buyer, "nonce_unused", used)
                with pytest.raises(Gap, match="authorization"):
                    await cold().resume_unsent(h)
                temp.setattr(buyer, "nonce_unused", unused)
                await cold().resume_unsent(h)
                with pytest.raises(ValueError):
                    await cold().resume_unsent(h)
            assert cold().status()["next"] == "purchase" and not facilitator
        await cold().advance(h, "purchase", lambda msg: sign(key, msg))
        with pytest.raises(ValueError):
            await cold().resume_unsent(h)
        with pytest.raises(Gap):
            await cold().advance(h, "purchase", lambda _: pytest.fail("second charge"))
    async with cli() as h:
        await cold().advance(h, "observe")
    monkeypatch.delenv("TASKPURSE_SETTLEMENT")
    async with app.router.lifespan_context(app), cli() as h:
        await cold().advance(h, "retrieve", lambda msg: sign(key, msg))
    final = cold().status()
    assert final["answer"]["matches"][0]["ledger"] == 25
    assert final["next"] is None and final["jobs"][0]["digest"] == result.digest()
    assert (
        final["jobs"][1]["state"] == "declined"
        and final["remaining_stellar_units"] == 4500000
    )
    assert len(sent) == 5 and facilitator == ["verify", "settle"]


async def test_failed_setup_is_terminal(stack, monkeypatch):
    cold, _, _, _, approve, sent = stack

    async def failed(http, tx):
        assert tx == sent[0]
        raise receipts.Failed("Transaction failed")

    monkeypatch.setattr(receipts, "source", failed)
    async with httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: pytest.fail())
    ) as client:
        await cold().submit(client, "trust", approve)
        await cold().advance(client, "observe")
        assert (
            cold().status()["outcomes"] == {"trust": "failed"}
            and cold().status()["next"] is None
        )
        with pytest.raises(Gap):
            await cold().submit(client, "upload", approve)
    assert len(sent) == 1
