"""Read small, contiguous ranges. Short pages never establish completeness."""

import asyncio
import json
from collections import OrderedDict
from datetime import UTC, datetime, timedelta

import httpx

from .ledger import POOLS, Accounting, Gap, Json, Pool, Result, require

ARCHIVE = "https://archive-rpc.lightsail.network"
HORIZON = "https://horizon.stellar.org"
MAX_BYTES = 32 * 1024 * 1024
MAX_WINDOW = 8


class Offline(Exception):
    pass


class Throttled(Offline):
    """No fresh retries until the service has capacity."""


async def page(client: httpx.AsyncClient, seq: int, limit: int) -> list[Json]:
    for delay in (2, 4, 0):
        try:
            return await fetch_page(client, seq, limit)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code != 429:
                raise
            after = exc.response.headers.get("retry-after", "0")
            if not delay or not after.isdecimal() or len(after) > 2 or int(after) > 6:
                raise Throttled("Archive rate limited. Retry later.") from exc
            await asyncio.sleep(max(delay, int(after)))
    raise Throttled("No page available")


async def fetch_page(client: httpx.AsyncClient, seq: int, limit: int) -> list[Json]:
    params = {"startLedger": seq, "pagination": {"limit": limit}, "xdrFormat": "json"}
    async with client.stream(
        "POST",
        ARCHIVE,
        json={"jsonrpc": "2.0", "id": 1, "method": "getLedgers", "params": params},
    ) as response:
        response.raise_for_status()
        buf = bytearray()
        async for chunk in response.aiter_bytes():
            buf.extend(chunk)
            require(len(buf) <= MAX_BYTES, "Archive response exceeds the read limit")
    payload = json.loads(buf)
    if "error" in payload:
        raise Gap("Archive cannot serve this range")
    docs: list[Json] = payload["result"]["ledgers"]
    require(0 < len(docs) <= limit, "Missing or overlong archive page")
    return docs


async def horizon_headers(
    client: httpx.AsyncClient, start: int, end: int
) -> list[Json]:
    # Horizon cursors are exclusive. Request one bounded page immediately
    # after the preceding ledger and require every sequence in order.
    if end == start + 1:
        response = await client.get(f"{HORIZON}/ledgers/{start}")
    else:
        response = await client.get(
            f"{HORIZON}/ledgers",
            params={
                "cursor": str((start - 1) << 32),
                "limit": end - start,
                "order": "asc",
            },
        )
    if response.status_code == 404:
        raise Gap("Ledger unavailable in Horizon")
    response.raise_for_status()
    data = response.json()
    rows: list[Json] = [data] if end == start + 1 else data["_embedded"]["records"]
    require(
        [row["sequence"] for row in rows] == list(range(start, end)),
        "Missing or out-of-order Horizon ledger",
    )
    return rows


async def read(client: httpx.AsyncClient, pool: Pool, start: int, end: int) -> Result:
    require(
        1 <= start < end <= 4294967295 and end - start <= MAX_WINDOW,
        "Invalid ledger range",
    )
    accounting = Accounting()
    headers = []
    seq = start
    while seq < end:
        try:
            if seq == start:
                horizon, docs = await asyncio.gather(
                    horizon_headers(client, start, end),
                    page(client, seq, min(2, end - seq)),
                )
            else:
                docs = await page(client, seq, min(2, end - seq))
            for doc in docs:
                require(doc["sequence"] == seq, "Nonconsecutive archive page")
                header = await asyncio.to_thread(
                    accounting.ledger, doc, horizon[seq - start], POOLS[pool], seq
                )
                headers.append(header)
                seq += 1
        except httpx.HTTPError as exc:
            if not headers:
                raise Offline(
                    "Stellar data source unavailable. Retry the same interval."
                ) from exc
            raise Gap(
                f"Read stopped at ledger {seq}. No partial total was published."
            ) from exc
        except Gap as exc:
            raise Gap(f"Ledger {seq} — {exc}") from exc
        except (
            TypeError,
            IndexError,
            KeyError,
            ValueError,
            AttributeError,
            OverflowError,
        ) as exc:
            raise Gap(f"Ledger {seq} has incomplete or unsupported metadata.") from exc
    return accounting.result(pool, headers)


class Archive:
    def __init__(self) -> None:
        self.cache: OrderedDict[tuple[Pool, int, int], Result] = OrderedDict()
        self.guards = [asyncio.Lock() for _ in range(8)]
        self.slots = asyncio.Semaphore(3)

    async def get(
        self, client: httpx.AsyncClient, pool: Pool, start: int, end: int
    ) -> Result:
        key = (pool, start, end)
        async with self.guards[hash(key) % len(self.guards)]:
            known = self.cache.get(key)
            if known and datetime.now(UTC) - known.checked_at < timedelta(minutes=15):
                return known
            async with self.slots:
                for attempt in range(2):
                    try:
                        result = await read(client, pool, start, end)
                        break
                    except Throttled:
                        raise
                    except Offline:
                        if attempt:
                            raise
                        await asyncio.sleep(0.3)
            self.cache[key] = result
            if len(self.cache) > 96:
                self.cache.popitem(last=False)
            return result
