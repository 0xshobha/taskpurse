import json
import os
from datetime import UTC, datetime

import httpx
import pytest
from fastapi.testclient import TestClient

from taskpurse.archive import read
from taskpurse.ledger import POOLS, USDC, Accounting, Gap, Header, cash_change, money
from taskpurse.main import app
from taskpurse.pricing import BASE_USDC, FASTAF, SEARCH_URL, forward_fee, offer

pool = POOLS["fixed"]


def header(n):
    return Header(
        sequence=n,
        hash=str(n),
        previous=str(n - 1),
        closed_at=datetime.now(UTC),
        transactions=1,
    )


def change(kind, value):
    return {
        kind: {
            "data": {
                "contract_data": {
                    "contract": USDC,
                    "key": {"vec": [{"symbol": "Balance"}, {"address": pool}]},
                    "val": {
                        "map": [
                            {"key": {"symbol": "amount"}, "val": {"i128": str(value)}}
                        ]
                    },
                }
            }
        }
    }


def event(contract, name, topics, data):
    return {
        "type": "contract",
        "contract_id": contract,
        "body": {"v0": {"topics": [{"symbol": name}, *topics], "data": data}},
    }


def op(name, delta, observed=None):
    actual = delta if observed is None else observed
    sender, receiver = (pool, "receiver") if actual < 0 else ("sender", pool)
    events = [
        event(
            pool,
            name,
            [{"address": USDC}, {"address": "position"}],
            {"vec": [{"i128": str(abs(delta))}]},
        ),
        event(
            USDC,
            "transfer",
            [{"address": sender}, {"address": receiver}],
            {"i128": str(abs(actual))},
        ),
    ]
    return {
        "changes": [change("state", 100), change("updated", 100 + actual)],
        "events": events,
    }


def test_instance_keys_and_unrelated_contracts():
    other = [
        {
            "state": {
                "data": {
                    "contract_data": {
                        "contract": contract,
                        "key": "ledger_key_contract_instance",
                    }
                }
            }
        }
        for contract in (pool, USDC)
    ]
    assert cash_change(other + [change("state", 20), change("updated", 10)], pool) == (
        20,
        10,
    )
    with pytest.raises(Gap):
        cash_change([change("updated", 20)], pool)


@pytest.mark.parametrize(
    "action,delta",
    [
        ("borrow", -30),
        ("repay", 30),
        ("flash_loan", -10),
        ("withdraw", -10),
        ("withdraw_collateral", -3),
        ("supply", 2),
        ("supply_collateral", 100),
    ],
)
def test_underlying_amounts(action, delta):
    book = Accounting()
    book.transaction(pool, 1, "abc", [op(action, delta)])
    result = book.result("fixed", [header(1)])
    assert result.cash_delta == money(delta)
    assert result.unmatched_transactions == 0
    assert result.actions[0].action == action


def test_interest_auction():
    book = Accounting()
    record = op("withdraw", -20)
    lot = {
        "key": {"symbol": "lot"},
        "val": {"map": [{"key": {"address": USDC}, "val": {"i128": "20"}}]},
    }
    record["events"][0] = event(
        pool, "fill_auction", [{"u32": 2}], {"vec": [{}, {}, {"map": [lot]}]}
    )
    book.transaction(pool, 1, "abc", [record])
    r = book.result("fixed", [header(1)])
    assert (
        r.withdrawals == 0
        and r.cash_delta == "-0.0000020"
        and r.actions[0].action == "interest_auction"
    )


def test_net_zero_cannot_hide_two_residuals():
    book = Accounting()
    one = op("withdraw", -2, -3)
    two = op("supply", 2, 3)
    two["changes"] = [change("state", 97), change("updated", 100)]
    for row in [one, two]:
        book.transaction(pool, 1, "tx", [row])
    r = book.result("fixed", [header(1)])
    assert (
        r.status == "unexplained"
        and r.unmatched_transactions == 2
        and r.residual == "0.0000000"
    )


def test_balance_and_transfer_must_agree():
    row = op("withdraw", -2)
    row["changes"][-1] = change("updated", 97)
    with pytest.raises(Gap, match="disagree"):
        Accounting().transaction(pool, 1, "abc", [row])


def test_no_false_coverage():
    with pytest.raises(Gap):
        Accounting().result("fixed", [header(1), header(3)])


@pytest.mark.parametrize("break_page", [False, True])
async def test_underfilled_nonterminal_page(break_page):
    starts = []

    def handle(req):
        if req.method == "GET":
            assert req.url.path == "/ledgers"
            assert dict(req.url.params) == {
                "cursor": str(10 << 32),
                "limit": "3",
                "order": "asc",
            }
            data = {
                "_embedded": {
                    "records": [
                        dict(
                            sequence=n,
                            hash=str(n),
                            prev_hash=str(n - 1),
                            closed_at="1970-01-01T00:00:00Z",
                            successful_transaction_count=0,
                            failed_transaction_count=0,
                            operation_count=0,
                        )
                        for n in range(11, 14)
                    ]
                }
            }
        else:
            n = json.loads(req.content)["params"]["startLedger"]
            starts.append(n)
            if n == 12 and break_page:
                raise httpx.ReadTimeout("missing")
            hdr = {
                "hash": str(n),
                "header": {"previous_ledger_hash": str(n - 1), "ledger_seq": n},
            }
            doc = {
                "sequence": n,
                "hash": str(n),
                "ledgerCloseTime": "0",
                "headerJson": hdr,
                "metadataJson": {"v2": {"ledger_header": hdr, "tx_processing": []}},
            }
            data = {"result": {"ledgers": [doc]}}
        return httpx.Response(200, json=data)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
        if break_page:
            with pytest.raises(Gap, match="12"):
                await read(client, "fixed", 11, 14)
        else:
            assert (await read(client, "fixed", 11, 14)).end == 14
            assert starts == [11, 12, 13]


def test_api_bounds():
    with TestClient(app) as client:
        for url in (
            "?start=0&end=1",
            "?start=1&end=10",
            "?start=2&end=2",
            "?start=1&end=2&pool=unknown",
        ):
            assert client.get("/v1/research" + url).status_code == 422


def test_fee_aliases_and_chain():
    row = {"finalityThreshold": 2000, "minimumFee": 0, "forwardFee": {"medium": 600}}
    assert forward_fee([row]) == 600
    row["forwardFee"]["med"] = 601
    with pytest.raises(Gap):
        forward_fee([row])
    quote = {
        "x402Version": 2,
        "resource": {"url": SEARCH_URL},
        "accepts": [
            {
                "amount": "1000",
                "maxTimeoutSeconds": 30,
                "scheme": "exact",
                "network": "eip155:84532",
                "payTo": FASTAF,
                "asset": BASE_USDC,
            }
        ],
    }
    assert offer(quote) == (1000, 30)
    quote["accepts"][0]["network"] = "eip155:8453"
    with pytest.raises(Gap):
        offer(quote)


@pytest.mark.skipif(os.getenv("PUBLIC_READS") != "1", reason="external archive opt-in")
@pytest.mark.parametrize(
    "start,net,positions,recipients",
    [
        (65934719, "-1420392.1990158", 1, 15),
        (65944279, "1567500.0000000", 0, 0),
        (65984798, "-0.0000006", 1, 1),
    ],
)
async def test_external_archive(start, net, positions, recipients):
    async with httpx.AsyncClient(timeout=15) as client:
        r = await read(client, "fixed", start, start + 1)
        assert (r.cash_delta, r.withdrawal_positions, r.recipients) == (
            net,
            positions,
            recipients,
        )
        assert r.status == "reconciled"


def test_equal_cash_movements_without_explanation_need_review():
    a = Accounting()
    a.transaction(
        pool,
        1,
        "abc",
        [
            {
                "changes": [],
                "events": [
                    op("supply", 20)["events"][1],
                    op("withdraw", -20)["events"][1],
                ],
            }
        ],
    )
    r = a.result("fixed", [header(1)])
    assert r.status == "unexplained"
    assert r.movements[0].gross_in == r.movements[0].gross_out == "0.0000020"


def test_actions_can_net_without_transfers():
    a = Accounting()
    a.transaction(
        pool,
        1,
        "abc",
        [
            {
                "changes": [],
                "events": [
                    op("supply", 20)["events"][0],
                    op("withdraw", -20)["events"][0],
                ],
            }
        ],
    )
    r = a.result("fixed", [header(1)])
    assert r.status == "reconciled" and "Cash moved both ways" not in r.finding
    assert r.movements[0].gross_in == r.movements[0].gross_out == "0.0000000"


@pytest.mark.parametrize("after,attempts", [("3", 2), ("120", 1), ("unknown", 1)])
async def test_throttled_page_retries_in_place_or_stops(monkeypatch, after, attempts):
    from taskpurse import archive

    calls = []
    delays = []

    async def pause(seconds):
        delays.append(seconds)

    monkeypatch.setattr(archive.asyncio, "sleep", pause)

    def serve(request):
        if request.method == "GET":
            assert request.url.path == "/ledgers/76"
            return httpx.Response(200, json={"sequence": 76})
        calls.append(json.loads(request.content)["params"]["startLedger"])
        if len(calls) == 1:
            return httpx.Response(429, headers={"Retry-After": after})
        return httpx.Response(200, json={"result": {"ledgers": [{"sequence": 76}]}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(serve)) as h:
        if attempts == 1:
            with pytest.raises(archive.Throttled):
                await archive.Archive().get(h, "fixed", 76, 77)
        else:
            assert await archive.page(h, 76, 1) == [{"sequence": 76}]
    assert calls == [76] * attempts and delays == ([3] if attempts == 2 else [])


@pytest.mark.parametrize(
    "sequences", [[11, 12], [11, 11, 13], [10, 11, 12], [11, 13, 12], [11, 12, 13, 14]]
)
async def test_incomplete_horizon_batch_never_gives_an_answer(sequences):
    from taskpurse.archive import horizon_headers

    def handle(req):
        return httpx.Response(
            200, json={"_embedded": {"records": [{"sequence": n} for n in sequences]}}
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as h:
        with pytest.raises(Gap, match="Horizon"):
            await horizon_headers(h, 11, 14)
