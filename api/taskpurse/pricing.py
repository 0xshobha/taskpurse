"""Unsigned comparisons. Neither endpoint can send money or retry a purchase."""

import asyncio
import base64
import json
from datetime import UTC, datetime
from typing import Literal

import httpx
from pydantic import BaseModel

from .ledger import Json, require

FEE_URL = "https://iris-api-sandbox.circle.com/v2/burn/USDC/fees/27/6?forward=true"
SEARCH_URL = "https://api.fastaf.co/x402/v1/demo/search?query=Blend+Protocol+Stellar+Fixed+Pool+December+2026"
BASE_USDC = "0x036CbD53842c5426634e7929541eC2318f3dCF7e"
FASTAF = "0x05B75e13f071A09A26B50a18Ce5BD02a0755d76F"
INDEX = "ecf788e3-d2ef-4fdd-9ece-8a2d96226ddf"


class Estimate(BaseModel):
    checked_at: datetime
    service: str = "FastAF search"
    chain: str = "Base Sepolia"
    price_micro: int
    shortfall_micro: int
    fee_micro: int
    total_micro: int
    timeout_seconds: int
    route: Literal["destination", "forward"]
    decision: Literal["decline", "hold"]
    reason: str


def forward_fee(rows: list[Json]) -> int:
    standard = [q for q in rows if q["finalityThreshold"] == 2000]
    require(
        len(standard) == 1 and standard[0]["minimumFee"] == 0, "Unsupported burn fee"
    )
    fees = standard[0]["forwardFee"]
    values = [fees[k] for k in ("med", "medium") if k in fees]
    require(
        len(set(values)) == 1
        and all(type(v) is int and 0 <= v < 10**10 for v in values),
        "Missing or ambiguous fee",
    )
    return int(values[0])


def offer(payload: Json) -> tuple[int, int]:
    require(
        payload["x402Version"] == 2 and payload["resource"]["url"] == SEARCH_URL,
        "Unknown resource",
    )
    items = [
        item
        for item in payload["accepts"]
        if item["network"] == "eip155:84532"
        and item["scheme"] == "exact"
        and item["asset"].lower() == BASE_USDC.lower()
        and item["payTo"].lower() == FASTAF.lower()
    ]
    require(len(items) == 1, "Unknown seller, network or asset")
    price = items[0]["amount"]
    ttl = items[0]["maxTimeoutSeconds"]
    require(
        isinstance(price, str)
        and price.isdecimal()
        and 0 < int(price) <= 10**9
        and type(ttl) is int
        and 0 < ttl <= 3600,
        "Invalid offer",
    )
    return int(price), int(ttl)


async def estimate(client: httpx.AsyncClient, base: int, cap: int) -> Estimate:
    search = await client.get(SEARCH_URL)
    require(search.status_code == 402, "No price available")
    price, ttl = offer(
        json.loads(base64.b64decode(search.headers["payment-required"], validate=True))
    )
    needed = max(price - base, 0)
    fee = 0
    if needed:
        quote = await client.get(FEE_URL)
        quote.raise_for_status()
        fee = forward_fee(quote.json())
    reason = "Order recovery is unverified. No purchase will be attempted."
    if fee > price:
        reason = "Forwarding alone costs more than the search."
    elif price + fee > cap:
        reason = "The combined cost exceeds the job limit."
    return Estimate(
        checked_at=datetime.now(UTC),
        price_micro=price,
        fee_micro=fee,
        shortfall_micro=needed,
        total_micro=price + fee,
        timeout_seconds=ttl,
        route="forward" if needed else "destination",
        decision="decline" if fee > price or price + fee > cap else "hold",
        reason=reason,
    )


class Observation(BaseModel):
    timestamp: datetime
    supply_usd: int
    borrow_usd: int
    tvl_usd: int


class Comparison(BaseModel):
    start: Observation
    end: Observation
    supply_change: int
    borrow_change: int
    tvl_change: int


async def comparison(client: httpx.AsyncClient) -> Comparison:
    chart, balances = await asyncio.gather(
        *(
            client.get(f"https://yields.llama.fi/{path}/{INDEX}")
            for path in ("chart", "chartLendBorrow")
        )
    )
    chart.raise_for_status()
    balances.raise_for_status()

    def sample(day: str) -> Observation:
        (a,) = [x for x in chart.json()["data"] if x["timestamp"].startswith(day)]
        (b,) = [x for x in balances.json()["data"] if x["timestamp"] == a["timestamp"]]
        result = Observation(
            timestamp=a["timestamp"],
            supply_usd=b["totalSupplyUsd"],
            borrow_usd=b["totalBorrowUsd"],
            tvl_usd=a["tvlUsd"],
        )
        require(
            result.supply_usd - result.borrow_usd == result.tvl_usd,
            "Index and underlying observations diverge",
        )
        return result

    a, b = sample("2026-12-03"), sample("2026-12-05")
    return Comparison(
        start=a,
        end=b,
        supply_change=b.supply_usd - a.supply_usd,
        borrow_change=b.borrow_usd - a.borrow_usd,
        tvl_change=b.tvl_usd - a.tvl_usd,
    )
