"""Follow a withdrawal position across contiguous, independently checked pages."""

import asyncio
import hashlib
import json

import httpx
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .archive import MAX_WINDOW, Archive, Offline
from .ledger import POOLS, USDC, Gap, Pool, Result, money, require

router = APIRouter(prefix="/v1")


class Investigation(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    pool: Pool
    start: int = Field(strict=True, ge=1)
    end: int = Field(strict=True)
    follow: int = Field(strict=True, ge=1, le=32)

    @model_validator(mode="after")
    def bounds(self) -> "Investigation":
        if not (
            0 < self.end - self.start <= MAX_WINDOW
            and self.end + self.follow <= 4294967295
        ):
            raise ValueError("Invalid baseline or follow-up range")
        return self

    def scope(self) -> str:
        return f"repeat:v1:{self.pool}:{self.start}:{self.end}:{self.follow}"


class Repeat(BaseModel):
    ledger: int
    tx: str
    amount: str


class Timeline(BaseModel):
    question: Investigation
    position: str
    matches: list[Repeat]
    pages: list[Result]

    @staticmethod
    def _sha256(value: dict[str, object]) -> str:
        encoded = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
        return hashlib.sha256(encoded).hexdigest()

    def digest(self) -> str:
        """Hash of the delivered file, including the original observation times."""
        return self._sha256(self.model_dump(mode="json"))

    def content_digest(self) -> str:
        """Reproducible research. Preserve ledger close times and omit only read times."""
        content = self.model_dump(
            mode="json",
            include=set(Timeline.model_fields),
            exclude={"pages": {"__all__": {"checked_at"}}},
        )
        return self._sha256(content)

    def validate_delivery(self, expected: Investigation, digest: str) -> None:
        require(
            self.question == expected and self.digest() == digest,
            "Wrong report or digest",
        )
        require(self == join(expected, self.pages), "Inconsistent timeline")


class Distribution(BaseModel):
    """Gross USDC withdrawn after the baseline, in positive amounts."""

    withdrawals: int
    positions: int
    same_position: str
    other_positions: str
    total: str


def distribution(t: Timeline) -> Distribution:
    events = [pair for p in t.pages[1:] for pair in withdrawals(p)]
    require(
        len(events) == sum(p.withdrawals for p in t.pages[1:]),
        "Incomplete position attribution",
    )
    # All amounts originate in ledger.money and keep exactly seven decimal places.
    total = same = 0
    for position, event in events:
        raw = -int(event.amount.replace(".", ""))
        require(
            raw >= 0 and event.amount == money(-raw),
            "Unexpected withdrawal precision or sign",
        )
        total += raw
        if position == t.position:
            same += raw
    return Distribution(
        withdrawals=len(events),
        positions=len({p for p, _ in events}),
        same_position=money(same),
        other_positions=money(total - same),
        total=money(total),
    )


class FollowUp(Timeline):
    distribution: Distribution


def withdrawals(page: Result) -> list[tuple[str, Repeat]]:
    return [
        (e.position, Repeat(ledger=m.ledger, tx=m.tx, amount=e.amount))
        for m in page.movements
        for e in m.entries
        if e.action in ("withdraw", "withdraw_collateral") and e.position
    ]


def join(q: Investigation, pages: list[Result]) -> Timeline:
    require(
        len(pages) == 1 + (q.follow + MAX_WINDOW - 1) // MAX_WINDOW,
        "Incomplete follow-up",
    )
    cash = previous = None
    seen: set[str] = set()
    cursor = q.start
    for number, p in enumerate(pages):
        stop = min(cursor + MAX_WINDOW, q.end + q.follow) if number else q.end
        require(
            p.pool == q.pool
            and p.asset == USDC
            and p.contract == POOLS[q.pool]
            and p.start == cursor
            and p.end == stop
            and len(p.headers) == stop - cursor
            and p.status != "unexplained"
            and not p.unmatched_transactions,
            "The interval has missing or unexplained movements",
        )
        for h in p.headers:
            require(
                cursor == h.sequence and (previous is None or h.previous == previous),
                "Inconsistent ledger chain",
            )
            previous = h.hash
            cursor += 1
        for m in p.movements:
            require(
                m.tx not in seen and p.start <= m.ledger < p.end, "Unexpected movement"
            )
            seen.add(m.tx)
        if p.cash_before is not None:
            require(cash is None or cash == p.cash_before, "Cash changed between pages")
            cash = p.cash_after
    positions = {pos for pos, _ in withdrawals(pages[0])}
    require(len(positions) == 1, "Start with a single withdrawal position")
    (target,) = positions
    return Timeline(
        question=q,
        position=target,
        pages=pages,
        matches=[
            event for p in pages[1:] for pos, event in withdrawals(p) if pos == target
        ],
    )


async def investigate(
    archive: Archive, http: httpx.AsyncClient, q: Investigation
) -> Timeline:
    base = await archive.get(http, q.pool, q.start, q.end)
    require(
        base.status == "reconciled" and len({pos for pos, _ in withdrawals(base)}) == 1,
        "Start with a single reconciled withdrawal position",
    )
    pages = [base]
    for i in range(q.end, q.end + q.follow, MAX_WINDOW):
        pages.append(
            await archive.get(http, q.pool, i, min(q.end + q.follow, i + MAX_WINDOW))
        )
    return join(q, pages)


@router.post("/follow")
async def follow(request: Request, question: Investigation) -> FollowUp:
    """Check up to sixteen more ledgers for repeat withdrawals. Free, no signing."""
    if question.follow > 16:
        raise HTTPException(
            422, "Choose at most sixteen follow-up ledgers per free request."
        )
    try:
        async with asyncio.timeout(82):
            result = await investigate(
                request.app.state.archive, request.app.state.http, question
            )
            return FollowUp(**result.model_dump(), distribution=distribution(result))
    except Gap as exc:
        raise HTTPException(409, str(exc)) from exc
    except (Offline, TimeoutError) as exc:
        raise HTTPException(
            503, "Unable to check the entire interval. Retry the same question."
        ) from exc
