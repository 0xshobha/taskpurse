"""Nightshift over local stdio. Public research and transfer reconciliation only."""

import asyncio
from datetime import datetime
from typing import Annotated, Literal

import httpx
from mcp.server import MCPServer
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field

from taskpurse.archive import HORIZON, MAX_WINDOW, Archive, Offline
from taskpurse.check import Address, Amount, Burn, Instructions, Review, review
from taskpurse.follow import Distribution, Investigation, distribution, investigate
from taskpurse.ledger import Gap, Pool, Totals

server = MCPServer(
    "taskpurse_mcp",
    instructions="Read public Stellar records and reconcile testnet USDC credits. Amounts are exact USDC decimal strings. "
    "Separate positions from people and pool cash from withdrawable liquidity. "
    "No tool can place an order, move money or access a private job.",
    log_level="WARNING",
)
reads = ToolAnnotations(
    read_only_hint=True,
    destructive_hint=False,
    idempotent_hint=True,
    open_world_hint=True,
)
cache = Archive()
Start = Annotated[
    int,
    Field(
        strict=True,
        ge=1,
        le=4294967294,
        description="First ledger, inclusive. Try 65934719 for Fixed V2.",
    ),
]
Count = Annotated[
    int,
    Field(
        strict=True,
        ge=1,
        le=MAX_WINDOW,
        description="Number of baseline ledgers. Use 8 for YieldBlox starting at 65943628.",
    ),
]
More = Annotated[
    int,
    Field(
        strict=True,
        ge=1,
        le=32,
        description="Number of ledgers immediately after the baseline.",
    ),
]


class CashReport(BaseModel):
    pool: Pool
    first: int
    last_inclusive: int
    checked_at: datetime
    status: Literal["quiet", "reconciled", "unexplained"]
    finding: str
    cash_delta_usdc: str
    actions: list[Totals]
    withdrawals: int
    positions: int
    recipients: int
    unexplained_transactions: int
    residual_usdc: str
    ledgers: list[str]
    sample_transactions: list[str]


class PositionReport(BaseModel):
    request: Investigation
    position: str
    baseline_withdrawals: int
    repeat_withdrawals: int
    followup_only: Distribution
    first_repeat_ledger: int | None
    first_repeat_evidence: str | None
    content_sha256: str


def evidence(tx: str) -> str:
    return f"{HORIZON}/transactions/{tx}/effects?limit=200"


@server.tool(annotations=reads)
async def taskpurse_check_pool(
    pool: Pool, start: Start, count: Count = 1
) -> CashReport:
    """Explain a Blend pool's net USDC change. Check status before attributing it. Actions use signed amounts. Returns up to three transaction links."""
    if start + count > 4294967295:
        raise ValueError("Choose an earlier baseline.")
    try:
        async with (
            asyncio.timeout(45),
            httpx.AsyncClient(timeout=12, trust_env=False) as http,
        ):
            result = await cache.get(http, pool, start, start + count)
    except (Offline, TimeoutError) as exc:
        raise ValueError("Stellar is unavailable. Retry the same range later.") from exc
    return CashReport(
        pool=pool,
        first=start,
        last_inclusive=result.end - 1,
        checked_at=result.checked_at,
        status=result.status,
        finding=result.finding,
        cash_delta_usdc=result.cash_delta,
        actions=result.actions,
        withdrawals=result.withdrawals,
        positions=result.withdrawal_positions,
        recipients=result.recipients,
        unexplained_transactions=result.unmatched_transactions,
        residual_usdc=result.residual,
        ledgers=[f"{HORIZON}/ledgers/{h.sequence}" for h in result.headers],
        sample_transactions=[evidence(m.tx) for m in result.movements[:3]],
    )


@server.tool(annotations=reads)
async def taskpurse_follow_position(
    pool: Pool, start: Start, count: Count, follow: More = 16
) -> PositionReport:
    """Follow a single withdrawal position into subsequent ledgers. Gross totals exclude the baseline. Reads the public archive directly, with no seller or fee."""
    q = Investigation(pool=pool, start=start, end=start + count, follow=follow)
    try:
        async with (
            asyncio.timeout(115),
            httpx.AsyncClient(timeout=12, trust_env=False) as http,
        ):
            result = await investigate(cache, http, q)
    except (Offline, TimeoutError) as exc:
        raise ValueError(
            "Incomplete archive read. Retry the same interval later."
        ) from exc
    except Gap as exc:
        raise ValueError(f"Cannot verify this interval. {exc}") from exc
    first = result.matches[0] if result.matches else None
    return PositionReport(
        request=q,
        position=result.position,
        baseline_withdrawals=result.pages[0].withdrawals,
        repeat_withdrawals=len(result.matches),
        followup_only=distribution(result),
        first_repeat_ledger=first.ledger if first else None,
        first_repeat_evidence=evidence(first.tx) if first else None,
        content_sha256=result.content_digest(),
    )


@server.tool(annotations=reads)
async def taskpurse_check_transfer(
    burn: Burn,
    recipient: Address | None = None,
    credit_usdc: Amount | None = None,
    max_debit_usdc: Amount | None = None,
) -> Review:
    """Check one Stellar Testnet burn against a finalized Base Sepolia credit. Use 'recorded' alone for Nightshift. Supply USDC as decimal strings. Check status and differences. A credit cannot establish seller payment or delivery."""
    instructions = Instructions(
        burn=burn,
        recipient=recipient,
        credit_usdc=credit_usdc,
        max_debit_usdc=max_debit_usdc,
    )
    async with httpx.AsyncClient(timeout=12, trust_env=False) as http:
        return await review(http, instructions)


if __name__ == "__main__":
    server.run(transport="stdio")
