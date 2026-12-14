"""Opt-in loopback seller. This application is separate from the browser API."""

import asyncio
import os
import time
from uuid import UUID

import httpx
import psycopg
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from . import orders, receipts
from .archive import Offline
from .commerce import FACILITATOR, NETWORK, Order, pack, unpack
from .follow import Investigation, investigate
from .ledger import Json, require
from .main import lifespan

app = FastAPI(title="TaskPurse first-party research seller", lifespan=lifespan)


class Purchase(BaseModel):
    model_config = ConfigDict(extra="forbid")
    payer: str = Field(pattern="^0x[0-9a-f]{40}$")
    question: Investigation


class Access(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str = Field(pattern="^[0-9a-f]{64}$")
    signature: str = Field(pattern="^0x[0-9a-fA-F]{130}$")


def reply(
    code: int, content: Json, headers: dict[str, str] | None = None
) -> JSONResponse:
    return JSONResponse(
        content,
        status_code=code,
        headers={
            "Cache-Control": "private, no-store",
            "X-Robots-Tag": "noindex",
            **(headers or {}),
        },
    )


def pending(job: UUID) -> JSONResponse:
    return reply(
        202,
        {
            "job": str(job),
            "status": "unresolved",
            "next": "Authenticate the existing order. Do not pay again.",
        },
    )


def terms(job: UUID, p: Purchase) -> Order:
    if p.question.follow <= 16:
        raise HTTPException(409, "Use the free follow-up for this interval.")
    try:
        return Order(
            job=job,
            question=p.question,
            payer=p.payer,
            seller=os.environ["TASKPURSE_PAYEE"].lower(),
            price=int(os.environ["TASKPURSE_PRICE_MICRO"]),
        )
    except (KeyError, ValueError) as exc:
        raise HTTPException(503, "No valid first-party offer configured.") from exc


@app.post("/orders/{job}")
async def purchase(request: Request, job: UUID, p: Purchase) -> JSONResponse:
    order = terms(job, p)
    previous = await asyncio.to_thread(orders.existing, order)
    if previous:
        return pending(previous)
    signature = request.headers.get("payment-signature")
    if not signature:
        return reply(
            402,
            {
                "seller": "TaskPurse (first party)",
                "scope": order.question.scope(),
                "nonce": order.nonce(),
                "settlement_enabled": os.getenv("TASKPURSE_SETTLEMENT")
                == "base-sepolia",
                "alternative": "Reconstruct the interval using free eight-ledger reads.",
            },
            {"PAYMENT-REQUIRED": pack(order.offer())},
        )
    if os.getenv("TASKPURSE_SETTLEMENT") != "base-sepolia":
        raise HTTPException(403, "Settlement is disabled.")
    try:
        data = unpack(signature)
        expires = order.verify(data, int(time.time()))
    except (KeyError, ValueError, TypeError, OverflowError, AttributeError) as exc:
        raise HTTPException(403, "Invalid order authorization.") from exc

    http: httpx.AsyncClient = request.app.state.http
    message = {
        "x402Version": 2,
        "paymentPayload": data,
        "paymentRequirements": order.terms(),
    }
    try:
        async with asyncio.timeout(125):
            resp = await http.post(FACILITATOR + "/verify", json=message)
            resp.raise_for_status()
            checked = resp.json()
            require(
                checked["isValid"] is True and checked["payer"].lower() == order.payer,
                "Authorization not verified",
            )
            result = await investigate(request.app.state.archive, http, order.question)
            block = int(
                await receipts.rpc(http, receipts.BASE, "eth_blockNumber", []), 16
            )
            require(
                int(await receipts.rpc(http, receipts.BASE, "eth_chainId", []), 16)
                == 84532,
                "Wrong network",
            )
            require(expires > time.time() + 15, "Payment expired before delivery")
    except (
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        Offline,
        receipts.Pending,
        httpx.HTTPError,
        TimeoutError,
    ) as exc:
        raise HTTPException(
            409, "Order incomplete. This service did not request settlement."
        ) from exc
    # This durable insert is the only permit to call /settle. It survives loss of
    # the entire response, and a duplicate request cannot obtain another permit.
    saved = await asyncio.to_thread(orders.prepare, order, result, block, expires)
    if not saved:
        conflict = await asyncio.to_thread(orders.existing, order)
        return pending(conflict or job)
    try:
        resp = await http.post(FACILITATOR + "/settle", json=message, timeout=35)
        resp.raise_for_status()
        receipt = resp.json()
        require(
            receipt["success"] is True
            and receipt["network"] == NETWORK
            and receipt["payer"].lower() == order.payer,
            "Unknown settlement",
        )
        tx = receipt["transaction"].lower()
        await asyncio.to_thread(orders.remember, job, tx)
        # The facilitator may report success well before Base finality.
        return reply(
            202,
            {
                "job": str(job),
                "status": "confirming",
                "transaction": tx,
                "next": "Retrieve the result with a fresh authentication challenge.",
            },
            {
                "PAYMENT-RESPONSE": pack(
                    {
                        "success": True,
                        "network": NETWORK,
                        "payer": order.payer,
                        "transaction": tx,
                    }
                )
            },
        )
    except (
        httpx.HTTPError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        psycopg.Error,
    ):
        return pending(job)


@app.post("/lookup/{job}/challenge")
async def challenge(job: UUID, request: Request) -> JSONResponse:
    if "payment-signature" in request.headers:
        raise HTTPException(400, "Retrieval never accepts payment.")
    try:
        key = await asyncio.to_thread(orders.challenge, job)
    except LookupError as exc:
        raise HTTPException(404, "No stored order.") from exc
    return reply(200, {"token": key, "expires_in": 180})


@app.post("/lookup/{job}")
async def retrieve(job: UUID, access: Access, request: Request) -> JSONResponse:
    """EOA authentication only. Has no route to verification or settlement by a facilitator."""
    if "payment-signature" in request.headers:
        raise HTTPException(400, "Retrieval never accepts payment.")
    try:
        rec = await asyncio.to_thread(
            orders.authenticate, job, access.token, access.signature
        )
    except (LookupError, ValueError, TypeError) as exc:
        raise HTTPException(
            403, "Request a fresh challenge for the original buyer."
        ) from exc
    try:
        item = await orders.verified(request.app.state.http, rec)
    except (
        httpx.HTTPError,
        ValueError,
        KeyError,
        AttributeError,
        TypeError,
        receipts.Pending,
        psycopg.Error,
    ):
        return pending(job)
    return reply(
        200,
        {
            "job": str(job),
            "status": "confirmed",
            "nonce": item.order.nonce(),
            "transaction": item.transaction,
            "digest": item.digest,
            "report": item.report.model_dump(mode="json"),
        },
    )
