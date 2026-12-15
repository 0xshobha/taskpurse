import json
import os
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from taskpurse import check, dispatch, main, run
from taskpurse.ledger import Gap


@pytest.mark.skipif(os.getenv("PUBLIC_READS") != "1", reason="public testnet")
async def test_signed_trial():
    async with main.lifespan(main.app):
        data = await run.replay(SimpleNamespace(app=main.app))
    assert data.initial == "1.1000000" and data.after_dispatch == "0.4477270"
    assert data.mint_block == 71739963 and data.sent == "0.6522730"
    assert data.finalized_block >= 71748280
    assert data.mint.net_micro == 600000 and data.mint.fee_micro == 52273
    assert (
        data.event_commitment
        == "0779017d698a629cb2d899c2c68c16c2250c2de478506d7654fcfdb94ecc7087"
    )
    assert data.treasury.wasm_sha256 == run.dep.SHA256
    assert data.dispatch_fee_xlm == "0.0058026"
    assert data.settlement_block == 71748280
    assert (
        data.settlement.nonce
        == "0xba639f128abbfc4b8ea202365b1630ea7399f8020d1bb9490743d5ac586937f9"
    )
    assert data.settlement.buyer == data.mint.recipient
    assert data.settlement.amount_micro == 600000
    async with httpx.AsyncClient(timeout=15) as http:
        tx = (
            (await http.get(run.proof.HORIZON + "/transactions/" + run.BURN))
            .raise_for_status()
            .json()
        )
    events = json.loads(
        Path(run.__file__).with_name("dispatch-events.json").read_text()
    )
    _, verified = dispatch.committed_events(tx, events)
    transfer = data.mint
    assert isinstance(transfer, run.proof.Transfer)
    assert transfer.burn == run.BURN and transfer.ledger == tx["ledger"]
    assert check.linked_job(verified, transfer) == run.JOB
    with pytest.raises(Gap):
        check.linked_job(
            verified,
            transfer.model_copy(update={"gross_micro": transfer.gross_micro + 1}),
        )
    for altered in [events[:-1], events[::-1]]:
        with pytest.raises(Gap, match="do not match"):
            dispatch.committed_events(tx, altered)
    events[1]["body"]["v0"]["data"]["i128"] = "6522731"
    with pytest.raises(Gap, match="do not match"):
        dispatch.committed_events(tx, events)
    for id, signer in [
        (run.DEPOSIT, data.treasury.agent),
        (run.BURN, data.treasury.owner),
    ]:
        with pytest.raises(Gap):
            run.invocation(tx, id, signer, run.dep.CONTRACT, "dispatch")


def test_replay_only_links_the_right_order():
    from datetime import UTC, datetime

    from test_seller import payment_receipt

    from taskpurse.commerce import Order

    payer = "0x32e75afd623a2203876aca849099898e7869b2ab"
    order = Order(
        job=run.JOB, question=run.QUESTION, payer=payer, seller=run.SELLER, price=600000
    )
    m = run.proof.Mint(
        minted=run.MINT,
        block=1,
        nonce="bridge",
        depositor=run.dep.CONTRACT,
        recipient=payer,
        gross_micro=652273,
        max_fee_micro=52273,
        fee_micro=52273,
        net_micro=600000,
        route="forward",
        checked_at=datetime.now(UTC),
    )

    def receipt(o):
        return {**payment_receipt(o, run.SETTLEMENT), "blockNumber": "0x2"}

    assert run.check_sale(receipt(order), m).amount_micro == order.price
    for change in (
        {"price": 599999},
        {"seller": "0x" + "24" * 20},
        {"question": run.QUESTION.model_copy(update={"follow": 25})},
    ):
        with pytest.raises(Gap):
            run.check_sale(receipt(order.model_copy(update=change)), m)
    with pytest.raises(Gap):
        run.check_sale({**receipt(order), "blockNumber": "0x1"}, m)


def test_delivery_comparison_exposes_a_changed_result(monkeypatch):
    from test_follow import mini

    from taskpurse.follow import join

    question, pages = mini(24)
    report = join(question, pages)
    expected = report.content_digest()
    monkeypatch.setattr(run, "DELIVERED_CONTENT", expected)
    assert run.Reconstruction.compare(report).matches_delivery
    report.pages[-1].headers[-1].hash = "9" * 64
    check = run.Reconstruction.compare(report)
    assert not check.matches_delivery
    assert check.content_sha256 != check.recorded_content_sha256 == expected
