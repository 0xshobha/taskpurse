import json

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from test_receipts import sample

from taskpurse import check, main, receipts
from taskpurse.dispatch import BURN

BURN_A = "a" * 64
ADDRESS = "0x" + "ab" * 20


def provider(case="ok", net=500000):
    tx, message, receipt = sample(recipient=ADDRESS, net=net)
    message["destinationMintTxHash"] = receipt["transactionHash"]
    horizon = {"ledger": tx["ledger"], "hash": tx["txHash"], "successful": True}
    calls = []
    if case == "missing_metadata":
        tx.pop("resultMetaJson")
    if case == "other":
        tx["resultMetaJson"]["v4"]["operations"][0]["events"] = []
    if case == "route":
        events = tx["resultMetaJson"]["v4"]["operations"][0]["events"]
        receipts.fields(events[0]["body"]["v0"])["destination_domain"]["u32"] = 9
    if case == "failed":
        tx["status"], horizon["successful"] = "FAILED", False
    if case == "missing":
        tx["status"] = "NOT_FOUND"
    if case == "disagree":
        horizon["ledger"] += 1
    if case == "wrong_amount":
        receipt["logs"][-1]["data"] = "0x" + "00" * 32
    if case == "no_mint":
        message.pop("destinationMintTxHash")
    if case == "attesting":
        message["status"] = "pending_confirmations"

    def handle(req: httpx.Request):
        addr = str(req.url).split("?")[0]
        calls.append(addr)
        if addr.startswith(receipts.HORIZON + "/transactions/"):
            if case == "no_horizon":
                return httpx.Response(404)
            if case == "offline":
                raise httpx.ConnectTimeout("test")
            return httpx.Response(200, json=horizon)
        if addr == receipts.IRIS:
            assert dict(req.url.params) == {"transactionHash": BURN_A}
            if case == "busy":
                return httpx.Response(429)
            if case == "circle404":
                return httpx.Response(404)
            return httpx.Response(
                200, json={"messages": [message] * (2 if case == "ambiguous" else 1)}
            )
        query = json.loads(req.content)
        if addr == receipts.STELLAR:
            assert query["params"]["hash"] == BURN_A
            return httpx.Response(200, json={"result": tx})
        assert addr == receipts.BASE
        method = query["method"]
        if method == "eth_chainId":
            result = hex(84532)
        elif method == "eth_getTransactionReceipt":
            result = None if case == "no_receipt" else receipt
        else:
            assert method == "eth_getBlockByNumber"
            if case == "missing_block" and query["params"][0] != "finalized":
                return httpx.Response(200, json={"result": None})
            result = {
                "number": "0x0" if case == "finality" else "0x1",
                "hash": receipt["blockHash"],
                "transactions": [receipt["transactionHash"]],
            }
        return httpx.Response(200, json={"result": result})

    return httpx.MockTransport(handle), calls


@pytest.mark.parametrize(
    "case,stage,status,retryable",
    [
        ("other", "stellar", "unsupported", False),
        ("route", "stellar", "unsupported", False),
        ("disagree", "stellar", "conflict", False),
        ("missing", "stellar", "not_found", True),
        ("no_horizon", "stellar", "not_found", True),
        ("missing_metadata", "stellar", "unavailable", True),
        ("missing_block", "base", "unavailable", True),
        ("failed", "stellar", "failed", False),
        ("offline", "stellar", "unavailable", True),
        ("circle404", "circle", "awaiting_circle", True),
        ("attesting", "circle", "awaiting_circle", True),
        ("ambiguous", "circle", "conflict", False),
        ("busy", "circle", "unavailable", True),
        ("no_mint", "base", "awaiting_mint", True),
        ("no_receipt", "base", "awaiting_mint", True),
        ("finality", "base", "awaiting_finality", True),
        ("wrong_amount", "base", "conflict", False),
    ],
)
async def test_unresolved_stages_never_report_a_credit(case, stage, status, retryable):
    transport, calls = provider(case)
    async with httpx.AsyncClient(transport=transport) as http:
        report = await check.review(http, check.Instructions(burn=BURN_A.upper()))
    assert (report.stage, report.status, report.retryable) == (stage, status, retryable)
    assert report.credit is None and report.differences == []
    if case in ("no_mint", "no_receipt"):
        assert (report.mint is None) == (case == "no_mint")
        assert ("no destination hash" in report.guidance) == (case == "no_mint")
    if case == "missing":
        assert "Stellar RPC has no record" in report.guidance
    if stage == "stellar":
        assert receipts.IRIS not in calls
    if stage != "base":
        assert receipts.BASE not in calls


@pytest.mark.parametrize(
    "recipient,credit,limit,mismatches",
    [
        (ADDRESS.upper().replace("0X", "0x"), "0.5", "0.550000", []),
        (None, None, None, []),
        (None, "0.499999", "0.550001", ["credit"]),
        (None, "0.50", "0.549999", ["debit"]),
        ("0x" + "ac" * 20, "0.500001", "0.50", ["recipient", "credit", "debit"]),
    ],
)
async def test_credit_is_distinct_from_instructions(
    recipient, credit, limit, mismatches
):
    transport, _ = provider()
    intent = check.Instructions(
        burn=BURN_A.upper(),
        recipient=recipient,
        credit_usdc=credit,
        max_debit_usdc=limit,
    )
    async with httpx.AsyncClient(transport=transport) as http:
        report = await check.review(http, intent)
    assert report.status == ("exception" if mismatches else "confirmed")
    assert report.differences == mismatches
    assert report.credit.credit_usdc == "0.500000"
    assert report.credit.debit_usdc == "0.550000"
    assert report.credit.fee_usdc == report.credit.fee_limit_usdc == "0.050000"
    assert report.stage == "complete" and not report.retryable
    assert report.instructions.burn == BURN_A and report.job is None
    assert report.base_url.endswith(report.mint) and report.stellar_url.endswith(BURN_A)


async def test_precision_survives_json_and_comparison():
    transport, _ = provider(net=2**53 + 1)
    async with httpx.AsyncClient(transport=transport) as http:
        data = await check.review(
            http, check.Instructions(burn=BURN_A, credit_usdc="9007199254.740993")
        )
    assert data.status == "confirmed"
    assert (
        json.loads(data.model_dump_json())["credit"]["credit_usdc"]
        == "9007199254.740993"
    )


@pytest.mark.parametrize(
    "values",
    [
        {"burn": "a" * 65},
        {"burn": "a" * 63},
        {"burn": "0x" + BURN_A},
        {"burn": "https://example.com/" + BURN_A},
        {"recipient": "0x" + "0" * 40},
        {"recipient": "0x01"},
        {"credit_usdc": "0.0000001"},
        {"credit_usdc": "1e-6"},
        {"credit_usdc": 0.5},
        {"credit_usdc": "0"},
        {"max_debit_usdc": "-1"},
        {"max_debit_usdc": "9" * 32},
        {"fee_usdc": "1.25"},
    ],
)
def test_invalid_input(values):
    with pytest.raises(ValidationError):
        check.Instructions.model_validate({"burn": BURN_A, **values})


def test_alias_does_not_override_explicit_comparisons():
    original = check.Instructions(burn="recorded").resolve()
    assert original.burn == BURN and original.credit_usdc == "0.60"
    custom = check.Instructions(burn="recorded", credit_usdc="2").resolve()
    assert custom.credit_usdc == "2" and custom.recipient is None
    assert check.Instructions(burn=BURN).resolve().max_debit_usdc is None


def test_public_api_keeps_existing_strict_get_and_private_headers():
    with TestClient(main.app) as client:
        transport, _ = provider("attesting")
        old = main.app.state.http
        try:
            main.app.state.http = httpx.AsyncClient(transport=transport)
            url = "/v1/transfers/check"
            assert client.post(url, json={"burn": "a"}).status_code == 422
            result = client.post(url, json={"burn": BURN_A})
            assert (
                result.status_code == 200
                and result.json()["status"] == "awaiting_circle"
            )
            assert "no-store" in result.headers["Cache-Control"]
            assert "noindex" in result.headers["X-Robots-Tag"]
            assert client.get("/v1/transfers/" + BURN_A).status_code == 409
        finally:
            client.portal.call(main.app.state.http.aclose)
            main.app.state.http = old
