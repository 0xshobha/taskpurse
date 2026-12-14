"""All test signatures are from new in-memory accounts on a local-only domain."""

import os
import time
from uuid import uuid4

import httpx
import pytest
from eth_account import Account
from eth_hash.auto import keccak
from fastapi.testclient import TestClient
from test_follow import mini

from taskpurse import commerce, orders, receipts, seller, store
from taskpurse.follow import join
from taskpurse.pricing import BASE_USDC

db_only = pytest.mark.skipif(
    os.environ.get("TEST_POSTGRES") != "1", reason="local PostgreSQL opt-in"
)


def sign(account, message):
    return "0x" + bytes(account.sign_message(message).signature).hex()


def quote(monkeypatch):
    monkeypatch.setattr(commerce, "CHAIN", 31337)
    monkeypatch.setattr(commerce, "NETWORK", "eip155:31337")
    monkeypatch.setattr(seller, "NETWORK", "eip155:31337")
    identity = Account.create()
    q, pages = mini(24)
    o = commerce.Order(
        job=uuid4(),
        question=q,
        payer=identity.address.lower(),
        seller="0x" + "21" * 20,
        price=600000,
    )
    monkeypatch.setenv("TASKPURSE_PAYEE", o.seller)
    monkeypatch.setenv("TASKPURSE_PRICE_MICRO", str(o.price))
    monkeypatch.delenv("TASKPURSE_SETTLEMENT", raising=False)
    auth = o.authorization(int(time.time()))
    signed = o.payload(auth, sign(identity, commerce.payment_message(auth)))
    return o, identity, join(q, pages), signed


def payment_receipt(o, tx):
    def h(v):
        return "0x" + v.hex()

    def log(sig, indexed, data):
        return {
            "transactionHash": tx,
            "blockHash": "block",
            "address": BASE_USDC,
            "topics": [h(keccak(sig.encode())), *indexed],
            "data": h(data),
        }

    src = h(receipts.word(o.payer))
    dst = h(receipts.word(o.seller))
    return {
        "transactionHash": tx,
        "blockHash": "block",
        "status": "0x1",
        "logs": [
            log("AuthorizationUsed(address,bytes32)", [src, o.nonce()], b""),
            log("Transfer(address,address,uint256)", [src, dst], o.price.to_bytes(32)),
        ],
    }


def test_offer_is_bound_to_the_operating_terms(monkeypatch):
    o, identity, _, data = quote(monkeypatch)
    now = int(time.time())
    assert o.verify(data, now) > now
    for change in (
        {"job": uuid4()},
        {"price": 700000},
        {"seller": "0x" + "98" * 20},
        {"question": o.question.model_copy(update={"follow": 17})},
    ):
        with pytest.raises(ValueError):
            o.model_copy(update=change).verify(data, now)
    with pytest.raises(ValueError):
        o.verify(data, now + 181)
    with pytest.raises(ValueError):
        o.verify(
            o.payload(
                data["payload"]["authorization"],
                sign(identity, commerce.recovery_message(o, "a" * 64)),
            ),
            now,
        )
    with pytest.raises(ValueError):
        commerce.Order(**{**o.model_dump(), "question": mini()[0]})


@db_only
@pytest.mark.parametrize("drop_response", [True, False])
def test_cold_recovery_without_new_payment(monkeypatch, drop_response):
    o, identity, report, data = quote(monkeypatch)
    route = f"/orders/{o.job}"
    info = {"payer": o.payer, "question": o.question.model_dump()}
    headers = {"PAYMENT-SIGNATURE": commerce.pack(data)}
    lookup = f"/lookup/{o.job}"
    tx = "0x" + os.urandom(32).hex()
    history = []
    with store.connect() as db:
        store.migrate(db)

    async def assemble(*args):
        return report

    async def facilitate(self, url, **kwargs):
        assert url.startswith(commerce.FACILITATOR)
        assert kwargs["json"]["paymentRequirements"] == o.terms()
        history.append(url.split("/")[-1])
        result = {"payer": o.payer, "isValid": True}
        if url.endswith("/settle"):
            assert orders.load(o.job).report == report
            if drop_response:
                raise httpx.ReadTimeout("simulated lost acknowledgment")
            result = {
                "success": True,
                "transaction": tx,
                "network": commerce.NETWORK,
                "payer": o.payer,
            }
        return httpx.Response(200, json=result, request=httpx.Request("POST", url))

    async def rpc(http, base, method, args):
        if method == "eth_chainId":
            return hex(84532)
        if method == "eth_blockNumber":
            return "0xa"
        if method == "eth_getBlockByNumber":
            return {"number": "0xc"}
        assert method == "eth_getLogs" and args[0]["topics"][2] == o.nonce()
        return [{"transactionHash": tx}]

    async def finalized(client, candidate):
        assert candidate == tx
        return payment_receipt(o, tx)

    monkeypatch.setattr(seller, "investigate", assemble)
    monkeypatch.setattr(httpx.AsyncClient, "post", facilitate)
    monkeypatch.setattr(receipts, "rpc", rpc)
    monkeypatch.setattr(receipts, "base_receipt", finalized)
    with TestClient(seller.app) as client:
        first = client.post(route, json=info)
        assert first.status_code == 402
        assert commerce.unpack(first.headers["payment-required"]) == o.offer()
        assert client.post(route, json=info, headers=headers).status_code == 403
        assert not history
        monkeypatch.setenv("TASKPURSE_SETTLEMENT", "base-sepolia")
        resp = client.post(route, json=info, headers=headers)
        assert resp.status_code == 202 and "report" not in resp.json()
        assert bool(orders.load(o.job).transaction) is not drop_response
        assert not orders.load(o.job).confirmed
        assert client.post(route, json=info, headers=headers).status_code == 202
        assert client.post("/orders/" + str(uuid4()), json=info).json()["job"] == str(
            o.job
        )

    monkeypatch.delenv("TASKPURSE_SETTLEMENT")
    with TestClient(seller.app) as fresh:
        assert not fresh.app.state.archive.cache
        assert fresh.post(lookup + "/challenge", headers=headers).status_code == 400
        token = fresh.post(lookup + "/challenge").json()["token"]

        def challenge(signer):
            return {
                "token": token,
                "signature": sign(signer, commerce.recovery_message(o, token)),
            }

        assert fresh.post(lookup, json=challenge(Account.create())).status_code == 403
        assert (
            fresh.post(lookup, json=challenge(identity), headers=headers).status_code
            == 400
        )
        body = challenge(identity)
        final = fresh.post(lookup, json=body)
        assert final.status_code == 200 and "payment-required" not in final.headers
        assert (
            final.json()["digest"] == report.digest()
            and final.json()["transaction"] == tx
        )
        assert fresh.post(lookup, json=body).status_code == 403
        assert orders.load(o.job).confirmed
        token = fresh.post(lookup + "/challenge").json()["token"]
        assert fresh.post(lookup, json=challenge(identity)).json() == final.json()
    assert history == ["verify", "settle"]
