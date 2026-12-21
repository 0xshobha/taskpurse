"""A browser can price and inspect scenarios, never submit financial evidence."""

import asyncio
import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from typing import Literal
from uuid import UUID, uuid4

import httpx
import psycopg
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from . import store
from .budget import Bid, Book, Money, Policy
from .pricing import FEE_URL, forward_fee

router = APIRouter(prefix="/v1/previews")
cookie = "tp_preview"


class Inputs(BaseModel):
    model_config = ConfigDict(extra="forbid")
    stellar_micro: Money
    floor_micro: Money
    base_micro: Money
    price_micro: Money = Field(
        description="Same price for each job, in millionths of USDC."
    )
    cap_micro: Money = Field(
        description="Maximum price plus forwarding fee per job, in millionths of USDC."
    )
    first: Literal["fixed", "yieldblox"]
    max_fee_micro: Money
    max_fee_bps: int = Field(ge=0, le=10000, strict=True)


class Choice(BaseModel):
    scope: str
    priority: int = Field(description="Higher priorities are evaluated first.")
    route: Literal["Base balance", "Circle forwarding", "Declined"]
    reason: str
    gross_stellar_units: int
    base_micro: int
    fee_micro: int


class Preview(BaseModel):
    preview_only: Literal[True] = True
    id: UUID
    created_at: datetime
    inputs: Inputs
    forward_fee_micro: int | None
    remaining_stellar_units: int
    remaining_base_micro: int
    decisions: list[Choice]


def identity(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def present(id: UUID, b: Book) -> Preview:
    p = b.policy
    high, low = sorted(b.jobs, key=lambda x: -x.bid.priority)
    inputs = Inputs(
        stellar_micro=p.stellar_units // 10,
        floor_micro=p.floor_units // 10,
        base_micro=p.base_micro,
        price_micro=high.bid.price_micro,
        cap_micro=p.per_job_micro,
        first="fixed" if high.bid.scope == "fixed" else "yieldblox",
        max_fee_micro=p.max_fee_micro,
        max_fee_bps=p.max_fee_bps,
    )
    choices = [
        Choice(
            scope=j.bid.scope,
            priority=j.bid.priority,
            route="Declined"
            if j.stage == "declined"
            else "Circle forwarding"
            if j.source_units
            else "Base balance",
            reason=j.reason,
            gross_stellar_units=j.source_units,
            base_micro=j.base_held,
            fee_micro=j.fee_micro,
        )
        for j in (high, low)
    ]
    return Preview(
        id=id,
        created_at=p.expires - timedelta(minutes=5),
        inputs=inputs,
        forward_fee_micro=high.bid.fee_micro
        if p.base_micro < high.bid.price_micro * 2
        else None,
        remaining_stellar_units=b.free_source,
        remaining_base_micro=b.free_base,
        decisions=choices,
    )


def plan(tenant: str, data: Inputs, fee: int) -> Preview:
    expires = datetime.now(UTC) + timedelta(minutes=5)
    # Non-signing, per-preview identifiers keep the operator's real wallets out of the app.
    seller = "0x" + secrets.token_hex(20)
    p = Policy(
        treasury="preview:" + uuid4().hex,
        agent="Nightshift",
        recipient="0x" + secrets.token_hex(20),
        seller=seller,
        stellar_units=data.stellar_micro * 10,
        floor_units=data.floor_micro * 10,
        base_micro=data.base_micro,
        period_micro=data.cap_micro * 2,
        per_job_micro=data.cap_micro,
        max_fee_micro=data.max_fee_micro,
        max_fee_bps=data.max_fee_bps,
        expires=expires,
    )
    bids = [
        Bid(
            job=uuid4(),
            scope=scope,
            seller=seller,
            priority=2 if data.first == scope else 1,
            expires=expires,
            price_micro=data.price_micro,
            fee_micro=fee,
            route="forward",
        )
        for scope in ("fixed", "yieldblox")
    ]
    with store.connect() as db:
        id = store.create(db, tenant, uuid4(), p, bids, preview=True)
        return present(id, store.allocate(db, tenant, id))


@router.post(
    "",
    status_code=201,
    responses={403: {"description": "Missing or incorrect X-TaskPurse header."}},
    openapi_extra={
        "parameters": [
            {
                "in": "header",
                "name": "X-TaskPurse",
                "required": True,
                "schema": {"type": "string", "enum": ["preview"]},
                "example": "preview",
            }
        ]
    },
)
async def preview(data: Inputs, request: Request, response: Response) -> Preview:
    """Save a hypothetical budget. Send X-TaskPurse: preview. Keep the returned cookie for /latest. Circle sandbox supplies fees. No spending."""
    if request.headers.get("x-taskpurse") != "preview":
        raise HTTPException(
            403, "Send X-TaskPurse: preview to save a budget comparison."
        )
    if data.max_fee_micro >= data.cap_micro:
        raise HTTPException(422, "Set a fee cap below the per-job limit.")
    if (
        data.floor_micro > data.stellar_micro
        or min(data.cap_micro, data.price_micro) == 0
        or max(data.model_dump(exclude={"first"}).values()) > 10**10
    ):
        raise HTTPException(
            422,
            "Use positive job prices and limits. The reserve cannot exceed the balance.",
        )
    key = request.cookies.get(cookie) or secrets.token_urlsafe(32)
    fee = 0
    if data.base_micro < 2 * data.price_micro:
        try:
            r = await request.app.state.http.get(FEE_URL)
            r.raise_for_status()
            fee = forward_fee(r.json())
        except (
            httpx.HTTPError,
            TypeError,
            ValueError,
            KeyError,
            AttributeError,
        ) as exc:
            raise HTTPException(
                503, "Circle forwarding price unavailable. No plan saved."
            ) from exc
    try:
        result = await asyncio.to_thread(plan, identity(key), data, fee)
    except psycopg.Error as exc:
        raise HTTPException(
            503, "Budget storage is offline. Free research is still available."
        ) from exc
    response.set_cookie(
        cookie,
        key,
        httponly=True,
        samesite="strict",
        secure=request.url.scheme == "https",
        max_age=86400,
    )
    response.headers["Cache-Control"] = "private, no-store"
    return result


@router.get(
    "/latest", responses={404: {"description": "No saved preview for this session."}}
)
def last(request: Request, response: Response) -> Preview:
    """Return the latest comparison using the cookie from POST /v1/previews. Hosted previews can expire on restart."""
    key = request.cookies.get(cookie)
    response.headers["Cache-Control"] = "private, no-store"
    if key:
        try:
            with store.connect() as db:
                row = db.execute(
                    "SELECT id,book FROM purses WHERE preview AND tenant=%s AND created_at>now()-interval '1 day' ORDER BY created_at DESC LIMIT 1",
                    (identity(key),),
                ).fetchone()
                if row:
                    return present(UUID(str(row[0])), Book.model_validate(row[1]))
        except psycopg.Error as exc:
            raise HTTPException(503, "Budget storage is offline.") from exc
    raise HTTPException(404, "No previous preview for this browser")
