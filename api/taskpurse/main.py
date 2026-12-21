import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Annotated

import httpx
from fastapi import FastAPI, HTTPException, Query, Request, Response

from .archive import MAX_WINDOW, Archive, Offline
from .check import router as checks
from .deployment import router as deployment
from .follow import router as follow
from .ledger import Gap, Pool, Result
from .preview import router as previews
from .pricing import Comparison, Estimate, comparison, estimate
from .receipts import router as receipts
from .run import router as run


import utils.transport
import utils.session
@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    async with httpx.AsyncClient(
        timeout=12, headers={"User-Agent": "TaskPurse/0.1"}
    ) as client:
        app.state.http = client
        app.state.archive = Archive()
        yield


app = FastAPI(
    title="TaskPurse",
    version="0.1.0",
    lifespan=lifespan,
    description="Read-only research. USDC changes are seven-place decimal strings. Test quotes use millionths of a USDC. No GET request can sign a payment.",
)
Ledger = Annotated[int, Query(ge=1, le=4294967295)]
Micro = Annotated[int, Query(ge=0, le=10**10)]


@app.middleware("http")
async def private_results(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    response = await call_next(request)
    if request.url.path.startswith("/v1/"):
        response.headers["X-Robots-Tag"] = "noindex, nofollow"
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
    return response


@app.get("/v1/research")
async def research(
    request: Request, start: Ledger, end: Ledger, pool: Pool = "fixed"
) -> Result:
    """Inspect up to eight consecutive public Stellar ledgers. Start inclusive, end exclusive."""
    if not 0 < end - start <= MAX_WINDOW:
        raise HTTPException(
            422, "Select between one and eight ledgers. The end is exclusive."
        )
    archive: Archive = request.app.state.archive
    try:
        async with asyncio.timeout(40):
            return await archive.get(request.app.state.http, pool, start, end)
    except Gap as exc:
        raise HTTPException(409, str(exc)) from exc
    except (Offline, TimeoutError) as exc:
        raise HTTPException(
            503, "Public ledger service unavailable. Retry this interval."
        ) from exc


@app.get("/v1/search-price")
async def price(
    request: Request, base_micro: Micro = 0, cap_micro: Micro = 10000
) -> Estimate:
    """Price an optional public announcement search. No purchase. Base balance is illustrative."""
    try:
        return await estimate(request.app.state.http, base_micro, cap_micro)
    except (httpx.HTTPError, KeyError, ValueError, TypeError, AttributeError) as exc:
        raise HTTPException(503, "No verified search price. No payment made.") from exc


@app.get("/v1/index")
async def index(request: Request) -> Comparison:
    """Compare reported USD supply and borrowing for Fixed V2, December 3 to 5, 2026."""
    try:
        return await comparison(request.app.state.http)
    except (httpx.HTTPError, KeyError, ValueError, TypeError, AttributeError) as exc:
        raise HTTPException(
            503, "The index could not be reconciled. Public ledger reads are separate."
        ) from exc


app.include_router(previews)
app.include_router(checks)
app.include_router(receipts)
app.include_router(follow)
app.include_router(deployment)
app.include_router(run)
