import os
from datetime import timedelta

import httpx
import pytest
from test_research import change, header, op, pool

from taskpurse.archive import Archive
from taskpurse.follow import FollowUp, Investigation, distribution, investigate, join
from taskpurse.ledger import Accounting, Gap


def mini(follow=16):
    q = Investigation(pool="fixed", start=1, end=2, follow=follow)
    b = Accounting()
    b.transaction(pool, 1, "a" * 64, [op("withdraw", -5)])
    pages = [b.result("fixed", [header(1)])]
    for i in range(2, 2 + follow, 8):
        book = Accounting()
        end = min(i + 8, 2 + follow)
        if end == 2 + follow:
            one = op("withdraw", -3)
            one["changes"] = [change("state", 95), change("updated", 92)]
            book.transaction(pool, end - 1, "b" * 64, [one])
        pages.append(book.result("fixed", [header(k) for k in range(i, end)]))
    return q, pages


def test_timeline_requires_consistent_pages_and_position():
    q, p = mini()
    t = join(q, p)
    assert len(t.matches) == 1 and t.matches[0].ledger == 17
    t.validate_delivery(q, t.digest())
    with pytest.raises(Gap):
        join(q, p[:-1])
    p[-1].movements[0].entries[0].position = "other"
    assert not join(q, p).matches
    p[-1].cash_before = "0.0000001"
    with pytest.raises(Gap):
        join(q, p)
    p[-1].headers[0].previous = "invalid"
    with pytest.raises(Gap, match="ledger chain"):
        join(q, p)


@pytest.mark.skipif(os.getenv("PUBLIC_READS") != "1", reason="public archive opt-in")
async def test_yieldblox_repeat():
    q = Investigation(pool="yieldblox", start=65943628, end=65943636, follow=16)
    async with httpx.AsyncClient(timeout=15) as h:
        result = await investigate(Archive(), h, q)
    assert [p.cash_delta for p in result.pages] == [
        "-3.2415980",
        "0.0000000",
        "-1.0804561",
    ]
    assert len(result.matches) == 1 and result.matches[0].ledger == 65943651
    result.validate_delivery(q, result.digest())


def test_gross_followup_excludes_baseline_and_preserves_stroops():
    q, p = mini()
    assert distribution(join(q, p)).same_position == "0.0000003"
    p[-1].movements[0].entries[0].position = "elsewhere"
    d = distribution(join(q, p))
    assert (
        d.total == d.other_positions == "0.0000003" and d.same_position == "0.0000000"
    )
    p[-1].movements[0].entries[0].position = None
    with pytest.raises(Gap, match="Incomplete position"):
        distribution(join(q, p))


@pytest.mark.skipif(os.getenv("PUBLIC_READS") != "1", reason="public archive opt-in")
async def test_fixed_followup_concentration():
    q = Investigation(pool="fixed", start=65934719, end=65934720, follow=16)
    async with httpx.AsyncClient(timeout=15) as h:
        t = await investigate(Archive(), h, q)
    d = distribution(t)
    assert (len(t.matches), d.withdrawals, d.positions) == (34, 35, 2)
    assert (d.same_position, d.other_positions, d.total) == (
        "666447.4288301",
        "0.0900000",
        "666447.5188301",
    )


def test_content_hash_excludes_local_read_times_but_pins_ledger_data():
    q, pages = mini(24)
    original = join(q, pages)
    repeat = original.model_copy(deep=True)
    for p in repeat.pages:
        p.checked_at += timedelta(hours=2)
    assert repeat.digest() != original.digest()
    assert repeat.content_digest() == original.content_digest()
    summary = FollowUp(**repeat.model_dump(), distribution=distribution(repeat))
    assert summary.content_digest() == original.content_digest()
    for update in ("time", "action", "position", "ledger", "total", "scope"):
        changed = repeat.model_copy(deep=True)
        page = changed.pages[-1]
        if update == "time":
            page.headers[0].closed_at += timedelta(seconds=1)
        if update == "action":
            page.movements[0].entries[0].action = "repay"
        if update == "position":
            changed.position = "another"
        if update == "ledger":
            page.headers[-1].hash = "0" * 64
        if update == "total":
            page.cash_delta = "-0.0000004"
        if update == "scope":
            changed.question = q.model_copy(update={"follow": 23})
        assert changed.content_digest() != original.content_digest()


async def test_public_follow_documents_its_own_limit():
    from taskpurse.main import app

    spec = app.openapi()
    body = spec["paths"]["/v1/follow"]["post"]["requestBody"]
    name = body["content"]["application/json"]["schema"]["$ref"].split("/")[-1]
    fields = spec["components"]["schemas"][name]["properties"]
    assert fields["follow"]["maximum"] == 16
    assert Investigation.model_json_schema()["properties"]["follow"]["maximum"] == 32
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/v1/follow", json={"pool": "fixed", "start": 1, "end": 2, "follow": 17}
        )
        assert response.status_code == 422
