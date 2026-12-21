"""Serialize both funding balances, job decisions and outbox events together."""

import os
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from uuid import UUID, uuid4

import psycopg
from psycopg.types.json import Jsonb

from .budget import Bid, Book, Job, Policy

type Database = psycopg.Connection[tuple[object, ...]]


def connect() -> psycopg.Connection[tuple[object, ...]]:
    host = Path(__file__).resolve().parents[2] / ".local" / "pg"
    # Linux limits Unix socket addresses to 107 bytes. For deep checkouts,
    # hold a short reference to the same directory until libpq connects.
    fd = None
    try:
        if len(os.fsencode(host / ".s.PGSQL.5432")) > 107:
            try:
                fd = os.open(host, os.O_DIRECTORY | os.O_PATH)
            except OSError as exc:
                raise psycopg.OperationalError(
                    "Cannot open the local PostgreSQL socket directory"
                ) from exc
            host = Path(f"/proc/self/fd/{fd}")
        return psycopg.connect(
            host=str(host),
            port=5432,
            user="taskpurse",
            dbname="taskpurse",
            connect_timeout=3,
        )
    finally:
        if fd is not None:
            os.close(fd)


def migrate(db: Database) -> None:
    db.execute(Path(__file__).with_name("schema.sql").read_text())


def create(
    db: Database,
    tenant: str,
    request_id: UUID,
    policy: Policy,
    bids: list[Bid],
    *,
    preview: bool,
) -> UUID:
    if not preview and policy.treasury.startswith("preview:"):
        raise ValueError("Preview budgets cannot be promoted")
    book = Book(policy=policy, jobs=[Job(bid=b) for b in bids])
    with db.transaction():
        row = db.execute(
            """INSERT INTO purses(id,tenant,request_id,preview,book)
          VALUES (%s,%s,%s,%s,%s) ON CONFLICT (tenant,request_id) DO NOTHING RETURNING id""",
            (uuid4(), tenant, request_id, preview, Jsonb(book.model_dump(mode="json"))),
        ).fetchone()
        if row is None:
            row = db.execute(
                "SELECT id,book,preview FROM purses WHERE tenant=%s AND request_id=%s",
                (tenant, request_id),
            ).fetchone()
            if row is None:
                raise LookupError
            old = Book.model_validate(row[1])
            if (
                old.policy != policy
                or [j.bid for j in old.jobs] != bids
                or row[2] != preview
            ):
                raise ValueError("Conflicting request identity")
        return UUID(str(row[0]))


def load(db: Database, tenant: str, purse: UUID) -> Book:
    row = db.execute(
        "SELECT book FROM purses WHERE tenant=%s AND id=%s", (tenant, purse)
    ).fetchone()
    if row is None:
        raise LookupError
    return Book.model_validate(row[0])


def update(
    db: Database,
    tenant: str,
    purse: UUID,
    transition: Callable[[Book, datetime], None],
    *,
    planning: bool = False,
) -> Book:
    with db.transaction():
        row = db.execute(
            "SELECT book,preview FROM purses WHERE id=%s AND tenant=%s FOR UPDATE",
            (purse, tenant),
        ).fetchone()
        if row is None:
            raise LookupError
        if row[1] and not planning:
            raise ValueError("Previews have no dispatch capability")
        clock = db.execute("SELECT clock_timestamp()").fetchone()
        assert clock and isinstance(clock[0], datetime)
        before = Book.model_validate(row[0])
        book = before.model_copy(deep=True)
        transition(book, clock[0])
        if before == book:
            return book
        if (
            book.policy != before.policy
            or book.free_source < book.policy.floor_units
            or (
                book.policy.source_allowance_units is not None
                and book.policy.stellar_units - book.free_source
                > book.policy.source_allowance_units
            )
            or book.free_base < 0
            or book.remaining < 0
        ):
            raise ValueError("Budget inconsistent")
        if before.version != book.version:
            db.execute(
                "INSERT INTO purse_events(purse,kind) VALUES (%s,%s)",
                (purse, book.status),
            )
        for j in book.jobs:
            old = before.selected(j.bid.job)
            if old.stage == j.stage:
                continue
            if j.mint and not old.mint:
                if not j.bridge_nonce:
                    raise ValueError("Missing bridge nonce")
                db.execute(
                    "INSERT INTO redeemed(bridge_nonce,purse,job) VALUES (%s,%s,%s)",
                    (j.bridge_nonce, purse, j.bid.job),
                )
            reference = {
                "burn_pending": j.burn,
                "mint_pending": j.message,
                "funded": j.mint,
                "held": j.mint,
                "payment_pending": j.payment_nonce,
                "paid": j.settlement,
            }.get(j.stage)
            # A single explicitly resumed, never transmitted order keeps the original
            # mint and nonce. Preserve both attempts in the append-only history.
            resumed = j.local_abort is not None and j.stage in (
                "funded",
                "payment_pending",
                "held",
            )
            kind = "resumed_" + j.stage if resumed else j.stage
            db.execute(
                "INSERT INTO purse_events(purse,job,kind,reference) VALUES (%s,%s,%s,%s)",
                (purse, j.bid.job, kind, reference),
            )
            db.execute(
                "UPDATE outbox SET done=true WHERE purse=%s AND job=%s AND stage=%s",
                (purse, j.bid.job, old.stage),
            )
            if not row[1] and j.stage in (
                "reserved",
                "burn_pending",
                "mint_pending",
                "funded",
                "payment_pending",
                "paid",
            ):
                if resumed:
                    reopened = db.execute(
                        """UPDATE outbox SET lease=NULL,until=NULL,done=false
                        WHERE purse=%s AND job=%s AND stage=%s AND done RETURNING job""",
                        (purse, j.bid.job, j.stage),
                    ).fetchone()
                    if not reopened:
                        raise ValueError("Missing completed stage for unsent order")
                    continue
                db.execute(
                    "INSERT INTO outbox(purse,job,stage) VALUES (%s,%s,%s)",
                    (purse, j.bid.job, j.stage),
                )
        db.execute(
            "UPDATE purses SET book=%s WHERE id=%s",
            (Jsonb(book.model_dump(mode="json")), purse),
        )
        return book


def allocate(db: Database, tenant: str, purse: UUID) -> Book:
    return update(db, tenant, purse, lambda b, t: b.allocate(t), planning=True)


def claim(
    db: Database, tenant: str, purse: UUID, *, job: UUID | None = None
) -> tuple[UUID, str, UUID] | None:
    token = uuid4()
    with db.transaction():
        row = db.execute(
            """WITH next AS (
            SELECT o.purse,o.job,o.stage FROM outbox o JOIN purses p ON p.id=o.purse
             WHERE o.purse=%s AND p.tenant=%s AND NOT p.preview AND NOT o.done AND (%s::uuid IS NULL OR o.job=%s::uuid)
             AND (o.until IS NULL OR o.until<clock_timestamp())
             AND (o.stage NOT IN ('reserved','funded') OR p.book->>'status'='active')
             ORDER BY o.job FOR UPDATE OF o SKIP LOCKED LIMIT 1
            )
            UPDATE outbox o SET lease=%s,until=clock_timestamp() + CASE WHEN o.stage='paid' THEN interval '210 seconds' ELSE interval '30 seconds' END
            FROM next WHERE (o.purse,o.job,o.stage)=(next.purse,next.job,next.stage)
            RETURNING o.job,o.stage""",
            (purse, tenant, job, job, token),
        ).fetchone()
        return (UUID(str(row[0])), str(row[1]), token) if row else None


def consume(
    db: Database,
    tenant: str,
    purse: UUID,
    lease: tuple[UUID, str, UUID],
    action: Callable[[Book, datetime], None],
) -> Book:
    job, stage, token = lease

    def guarded(b: Book, now: datetime) -> None:
        live = db.execute(
            """SELECT 1 FROM outbox WHERE purse=%s AND job=%s AND stage=%s AND lease=%s
        AND NOT done AND until>clock_timestamp() FOR UPDATE""",
            (purse, job, stage, token),
        ).fetchone()
        if not live or b.selected(job).stage != stage:
            raise ValueError("Stale lease")
        action(b, now)
        if b.selected(job).stage == stage:
            raise ValueError("No progress")

    return update(db, tenant, purse, guarded)
