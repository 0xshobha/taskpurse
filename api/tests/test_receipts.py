import os
from copy import deepcopy
from uuid import uuid4

import httpx
import pytest
from eth_abi.abi import encode
from eth_hash.auto import keccak
from stellar_sdk import StrKey
from test_budget import book_for, scenario

from taskpurse import receipts as r
from taskpurse.ledger import Gap
from taskpurse.worker import dispatch_identity, match


def hx(b):
    return "0x" + b.hex()


def sample(
    owner=None,
    recipient="0x" + "23" * 20,
    net=500000,
    nonce=None,
):
    owner = owner or StrKey.encode_contract(b"m" * 32)
    nonce = nonce or bytes.fromhex("af" * 32)
    gross = net + 50000
    dest = r.word(recipient)

    def u(n):
        return n.to_bytes(4)

    def v(n):
        return n.to_bytes(32)

    msg = (
        u(1)
        + u(27)
        + u(6)
        + r.ZERO
        + r.payload(r.MESSENGER)
        + r.word(r.TOKEN_MESSENGER)
        + r.ZERO
        + u(2000)
        + u(0)
    )
    msg += (
        u(1)
        + r.payload(r.ASSET)
        + dest
        + v(gross)
        + r.payload(owner)
        + v(50000)
        + v(0)
        + v(0)
        + r.HOOK
    )
    mint = (
        msg[:12]
        + nonce
        + msg[44:144]
        + u(2000)
        + msg[148:312]
        + v(50000)
        + v(2)
        + msg[376:]
    )

    def event(addr, action, topics, data):
        return {
            "contract_id": addr,
            "type": "contract",
            "body": {"v0": {"topics": [{"symbol": action}] + topics, "data": data}},
        }

    def fields(**kw):
        return {"map": [{"key": {"symbol": k}, "val": v} for k, v in kw.items()]}

    topics = [{"address": r.ASSET}, {"address": owner}, {"u32": 2000}]
    data = fields(
        amount={"i128": str(gross)},
        max_fee={"i128": "50000"},
        destination_domain={"u32": 6},
        mint_recipient={"bytes": dest.hex()},
        destination_token_messenger={"bytes": r.word(r.TOKEN_MESSENGER).hex()},
        destination_caller={"bytes": r.ZERO.hex()},
        hook_data={"bytes": r.HOOK.hex()},
    )
    events = [
        event(r.MESSENGER, "deposit_for_burn", topics, data),
        event(r.TRANSMITTER, "message_sent", [], fields(message={"bytes": msg.hex()})),
        event(
            r.ASSET,
            "transfer",
            [{"address": owner}, {"address": r.MESSENGER}],
            {"i128": str(10 * gross)},
        ),
        event(r.ASSET, "burn", [{"address": r.MESSENGER}], {"i128": str(10 * gross)}),
    ]
    tx = {
        "txHash": "a" * 64,
        "status": "SUCCESS",
        "ledger": 3,
        "resultMetaJson": {"v4": {"operations": [{"events": events}]}},
    }
    a = {
        "status": "complete",
        "message": hx(mint),
        "eventNonce": hx(nonce),
        "cctpVersion": 2,
    }
    receipt = {
        "transactionHash": hx(b"b" * 32),
        "blockHash": hx(b"k" * 32),
        "blockNumber": "0x1",
        "status": "0x1",
    }

    def log(addr, sig, topics, d):
        return {
            **receipt,
            "address": addr,
            "topics": [hx(keccak(sig.encode())), *map(hx, topics)],
            "data": hx(d),
        }

    receipt["logs"] = [
        log(
            r.MESSAGE_TRANSMITTER,
            "MessageReceived(address,uint32,bytes32,bytes32,uint32,bytes)",
            [r.ZERO, nonce, v(2000)],
            encode(
                ["uint32", "bytes32", "bytes"], [27, r.payload(r.MESSENGER), mint[148:]]
            ),
        ),
        log(
            r.TOKEN_MESSENGER,
            "MintAndWithdraw(address,uint256,address,uint256)",
            [dest, r.word(r.BASE_USDC)],
            v(net) + v(50000),
        ),
        log(r.BASE_USDC, "Transfer(address,address,uint256)", [r.ZERO, dest], v(net)),
    ]
    return tx, a, receipt


def test_exact_receipt_and_job_binding():
    tx, a, receipt = sample()
    t = r.reconcile(tx, a, receipt)
    assert t.net_micro == 500000 and t.gross_micro == 550000 and t.block == 1
    p, bids = scenario()
    b = book_for(
        p.model_copy(update={"recipient": t.recipient, "treasury": t.depositor}), bids
    )
    j = b.allocated[0]
    j.burn = tx["txHash"]
    match(b, j, t)
    with pytest.raises(Gap):
        match(b, j, t.model_copy(update={"recipient": "0x" + "99" * 20}))
    with pytest.raises(ValueError):
        dispatch_identity(tx, b, j)


@pytest.mark.parametrize(
    "offset", [12, 44, 76, 108, 140, 144, 152, 184, 216, 248, 280, 312, 344, 376]
)
def test_unknown_or_inconsistent_message(offset):
    tx, a, receipt = sample()
    raw = bytearray(r.raw(a["message"]))
    raw[offset] ^= 1
    a["message"] = hx(raw)
    with pytest.raises(ValueError):
        r.reconcile(tx, a, receipt)


def test_ambiguous_receipt_and_failed_status():
    tx, a, receipt = sample()
    bad = deepcopy(receipt)
    bad["logs"].append(bad["logs"][-1])
    with pytest.raises(ValueError):
        r.reconcile(tx, a, bad)
    with pytest.raises(Gap):
        r.reconcile(tx, a, {**receipt, "status": "0x0"})
    with pytest.raises(Gap):
        r.reconcile(tx, a, {**receipt, "blockNumber": "0x2"})


def test_payment_requires_authorization_and_transfer():
    _, _, receipt = sample()
    payer = "0x" + "11" * 20
    payee = "0x" + "23" * 20
    nonce = uuid4().bytes * 2
    transfer = receipt["logs"][-1]
    transfer["topics"][1] = hx(r.word(payer))
    event = {
        **transfer,
        "topics": [
            hx(keccak(b"AuthorizationUsed(address,bytes32)")),
            hx(r.word(payer)),
            hx(nonce),
        ],
        "data": "0x",
    }
    receipt["logs"] = [event, transfer]
    r.payment(receipt, payer, payee, nonce, 500000)
    with pytest.raises(ValueError):
        r.payment(receipt, payer, payee, nonce, 499999)
    event["topics"][0] = hx(keccak(b"AuthorizationCanceled(address,bytes32)"))
    with pytest.raises(ValueError):
        r.payment(receipt, payer, payee, nonce, 500000)


@pytest.mark.skipif(
    not os.getenv("REFERENCE_BURN"), reason="requires a retained public reference"
)
async def test_external_cctp():
    async with httpx.AsyncClient(timeout=15) as cli:
        result = await r.verify(cli, os.environ["REFERENCE_BURN"])
        assert (
            result.gross_micro == result.net_micro + result.fee_micro
            and result.net_micro > 0
        )


def test_restart_uses_only_saved_events():
    from taskpurse.worker import burn_record, job_key, restored

    tx, attested, receipt = sample()
    t = r.reconcile(tx, attested, receipt)
    p, bids = scenario()
    b = book_for(
        p.model_copy(update={"recipient": t.recipient, "treasury": t.depositor}), bids
    )
    j = b.allocated[0]
    j.burn = tx["txHash"]
    op = tx["resultMetaJson"]["v4"]["operations"][0]
    op["events"].append(
        {
            "type": "contract",
            "contract_id": t.depositor,
            "body": {
                "v0": {
                    "topics": [
                        {"symbol": "dispatched"},
                        {"bytes": job_key(j.bid.job).hex()},
                    ],
                    "data": {
                        "map": [
                            {"key": {"symbol": k}, "val": v}
                            for k, v in {
                                "version": {"u32": 1},
                                "gross": {"i128": "5500000"},
                                "max_fee": {"i128": "500000"},
                                "remaining": {"i128": "7500007"},
                            }.items()
                        ]
                    },
                }
            },
        }
    )
    op["events"].append({"type": "diagnostic"})
    record = burn_record(tx, t.depositor)
    assert "diagnostic" not in record.events_json
    replay = restored(j.burn, record)
    assert dispatch_identity(replay, b, j) == dispatch_identity(tx, b, j)
    match(b, j, r.reconcile(replay, attested, receipt))
