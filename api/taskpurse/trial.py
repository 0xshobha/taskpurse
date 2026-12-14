"""A single bounded trial. Persist intent before sending. Never retry a write."""

import asyncio
import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from uuid import UUID

import httpx
from stellar_sdk import (
    InvokeHostFunction,
    Keypair,
    SorobanServer,
    TransactionEnvelope,
    xdr,
)
from stellar_sdk.soroban_rpc import SendTransactionStatus

from . import buyer, receipts, store, testnet, worker
from .budget import Book, Policy
from .commerce import Order
from .follow import Timeline, distribution
from .ledger import Json, require
from .pricing import FEE_URL, forward_fee

STEPS = ("trust", "upload", "deploy", "deposit", "dispatch")
PRICE = 600_000
MAX_STROOPS = 50_000_000
type SignStellar = Callable[[str, TransactionEnvelope], TransactionEnvelope]


@dataclass(frozen=True)
class Trial:
    profile: testnet.Profile
    run: UUID
    wasm: bytes

    @property
    def binding(self) -> str:
        return hashlib.sha256(
            self.run.bytes + self.profile.model_dump_json().encode() + self.wasm
        ).hexdigest()

    @property
    def tenant(self) -> str:
        return "trial:" + self.profile.treasury

    @property
    def orders(self) -> list[Order]:
        return self.profile.orders(self.run, testnet.questions(), PRICE)

    def history(self, db: store.Database) -> tuple[dict[str, str], int, Policy]:
        rows = db.execute(
            """SELECT action,tx,max_stroops,binding,expires FROM trial_intents
            WHERE treasury=%s OR run=%s""",
            (self.profile.treasury, self.run),
        ).fetchall()
        expiry = (
            rows[0][4]
            if rows
            else (datetime.now(UTC) + timedelta(hours=2)).replace(microsecond=0)
        )
        assert isinstance(expiry, datetime)
        ids: dict[str, str] = {}
        spent = 0
        for action, tx, fee, binding, until in rows:
            require(
                binding == self.binding and until == expiry,
                "Wrong run, profile or Wasm",
            )
            assert isinstance(fee, int)
            ids[str(action)] = str(tx)
            spent += fee
        require(
            set(ids) == set(STEPS[: len(ids)]) and spent <= MAX_STROOPS,
            "Inconsistent trial history",
        )
        return ids, spent, self.profile.policy(expiry, 0)

    def purse(self, db: store.Database) -> UUID:
        row = db.execute(
            "SELECT id FROM purses WHERE tenant=%s AND request_id=%s AND NOT preview",
            (self.tenant, self.run),
        ).fetchone()
        if not row:
            raise LookupError("No dispatch intent")
        return UUID(str(row[0]))

    def status(self) -> Json:
        with store.connect() as db:
            ids, spent, p = self.history(db)
            outcomes = {
                str(action): str(outcome)
                for action, outcome in db.execute(
                    "SELECT action,outcome FROM trial_intents WHERE run=%s", (self.run,)
                ).fetchall()
            }
            require(set(ids) == set(outcomes), "Status changed. Read again.")
            next_step: str | None = STEPS[len(ids)] if len(ids) < len(STEPS) else None
            if p.expires <= datetime.now(UTC) + timedelta(minutes=5):
                next_step = None
            if "pending" in outcomes.values():
                next_step = "observe"
            if "failed" in outcomes.values():
                next_step = None
            result: Json = {
                "outcomes": outcomes,
                "expires": p.expires.isoformat() if ids else None,
                "treasury": p.treasury,
                "intent_hashes": ids,
                "network_fee_ceiling_used_stroops": spent,
                "next": next_step,
            }
            if "dispatch" not in ids:
                return result
            purse = self.purse(db)
            book = store.load(db, self.tenant, purse)
            primary = book.selected(self.orders[0].job)
            require(
                primary.burn == ids["dispatch"] and book.policy == p, "Unrelated trial"
            )
            if primary.message:
                outcomes["dispatch"] = "confirmed"
            result.update(
                next=None
                if outcomes["dispatch"] == "failed"
                else {
                    "burn_pending": "observe",
                    "mint_pending": "observe",
                    "funded": "purchase"
                    if buyer.window_fits(book, datetime.now(UTC))
                    else "observe",
                    "payment_pending": "observe",
                    "paid": "retrieve",
                }.get(primary.stage),
                policy=book.status,
                projected_remaining_stellar_units=book.free_source,
                remaining_stellar_units=book.free_source if primary.message else None,
                protected_stellar_units=p.floor_units,
                jobs=[
                    {
                        "scope": j.bid.scope,
                        "state": j.stage,
                        "reason": j.reason,
                        "gross_stellar_units": j.source_units,
                        "mint": j.mint,
                        "fee_micro": j.fee_micro - j.surplus_micro if j.mint else None,
                        "minted_micro": j.missing + j.surplus_micro if j.mint else None,
                        "surplus_micro": j.surplus_micro if j.mint else None,
                        "paid_micro": j.bid.price_micro if j.settlement else 0,
                        "settlement": j.settlement,
                        "digest": j.digest,
                    }
                    for j in book.jobs
                ],
            )
            if primary.stage == "delivered":
                row = db.execute(
                    "SELECT report FROM deliveries WHERE purse=%s AND job=%s",
                    (purse, primary.bid.job),
                ).fetchone()
                if not row:
                    raise LookupError("Missing local delivery")
                report = Timeline.model_validate(row[0])
                report.validate_delivery(self.orders[0].question, primary.digest or "")
                result = {
                    "answer": report.model_dump(mode="json", exclude={"pages"}),
                    "distribution": distribution(report).model_dump(),
                    **result,
                }
            return result

    def reserve(self, db: store.Database, p: Policy, fee: int) -> tuple[UUID, Book]:
        offers = testnet.bids(
            self.orders, fee, datetime.now(UTC) + timedelta(minutes=2)
        )
        purse = store.create(db, self.tenant, self.run, p, offers, preview=False)
        book = store.allocate(db, self.tenant, purse)
        require(
            [j.bid.job for j in book.allocated] == [self.orders[0].job]
            and book.jobs[0].stage == "reserved"
            and book.jobs[1].stage == "declined",
            "No single funded route within the mandate",
        )
        return purse, book

    def record(
        self,
        db: store.Database,
        action: str,
        p: Policy,
        tx: str,
        fee: int,
        purse: UUID | None,
    ) -> None:
        ids, spent, stored = self.history(db)
        require(
            len(ids) < len(STEPS)
            and action == STEPS[len(ids)]
            and (not ids or stored == p)
            and 100 <= fee <= MAX_STROOPS - spent,
            "Stale operation or network fee cap exceeded",
        )
        db.execute(
            """INSERT INTO trial_intents(treasury,run,action,binding,expires,tx,max_stroops)
            VALUES (%s,%s,%s,%s,%s,%s,%s)""",
            (p.treasury, self.run, action, self.binding, p.expires, tx, fee),
        )
        if action == "dispatch":
            if purse is None:
                raise ValueError("Missing purse")
            lease = store.claim(db, self.tenant, purse, job=self.orders[0].job)
            if not lease:
                raise ValueError("No reserved job")
            store.consume(
                db,
                self.tenant,
                purse,
                lease,
                lambda b, t: b.begin_burn(b.selected(lease[0]).bid, tx, t),
            )

    async def submit(
        self, http: httpx.AsyncClient, action: str, sign: SignStellar
    ) -> None:
        with store.connect() as db:
            ids, spent, p = self.history(db)
        require(
            len(ids) < len(STEPS) and action == STEPS[len(ids)],
            "Wrong step. Inspect existing hashes.",
        )
        require(
            self.status()["next"] == action, "Observe the previous transaction first"
        )
        require(
            p.expires > datetime.now(UTC) + timedelta(minutes=5), "Mandate near expiry"
        )
        fee = 0
        if action in ("deposit", "dispatch"):
            testnet.verify_state(self.profile, p, spent=0, funded=action == "dispatch")
        if action == "dispatch":
            fee = await self.route(http)
        server = SorobanServer(receipts.STELLAR)
        require(
            server.get_network().passphrase == testnet.PASSPHRASE,
            "Wrong Stellar network",
        )
        role = "tp-agent" if action == "dispatch" else "tp-owner"
        address = p.agent if action == "dispatch" else self.profile.owner
        source = server.load_account(address)
        # The trial has one owner and one job. No DB transaction spans broadcast.
        with store.connect() as db, db.transaction():
            purse = None
            if action == "dispatch":
                purse, book = self.reserve(db, p, fee)
                j = book.allocated[0]
                minimum = testnet.minimum_fee(self.profile, j.source_units)
                tx = testnet.dispatch(
                    self.profile, book, j.bid.job, source, fee, minimum
                )
            else:
                tx = testnet.setup(action, self.profile, p, source, self.wasm)
            if action != "trust":
                tx = server.prepare_transaction(tx)
                operation = tx.transaction.operations[0]
                require(
                    isinstance(operation, InvokeHostFunction)
                    and all(
                        a.credentials.type
                        == xdr.SorobanCredentialsType.SOROBAN_CREDENTIALS_SOURCE_ACCOUNT
                        for a in operation.auth
                    ),
                    "Additional signer required",
                )
            txid = tx.hash_hex()
            ceiling = tx.transaction.fee
            require(100 <= ceiling <= MAX_STROOPS - spent, "Network fee cap exceeded")
            self.record(db, action, p, txid, ceiling, purse)
            signed = sign(role, tx)
            require(
                signed.hash_hex() == txid
                and signed.network_passphrase == testnet.PASSPHRASE
                and len(signed.signatures) == 1,
                "Wallet changed the transaction",
            )
            Keypair.from_public_key(address).verify(
                signed.hash(), signed.signatures[0].signature
            )
        response = server.send_transaction(signed)
        require(
            response.hash == txid
            and response.status
            in (SendTransactionStatus.PENDING, SendTransactionStatus.DUPLICATE),
            "Broadcast unresolved. Review the saved hash. Do not resubmit.",
        )

    async def route(self, http: httpx.AsyncClient) -> int:
        enabled = await asyncio.gather(*(buyer.quote(http, o) for o in self.orders))
        require(all(enabled), "Seller settlement disabled")
        balances = await asyncio.gather(
            *(
                buyer.balance(http, self.profile.buyer, finalized=f)
                for f in [True, False]
            )
        )
        require(balances == [0, 0], "A funded buyer needs a new shortfall calculation")
        fee = forward_fee((await http.get(FEE_URL)).raise_for_status().json())
        require(fee <= 60_000, "Forwarding too expensive")
        return fee

    def outcome(self, tx: str, result: str) -> None:
        with store.connect() as db:
            db.execute(
                """UPDATE trial_intents SET outcome=%s WHERE tx=%s AND run=%s AND outcome='pending'""",
                (result, tx, self.run),
            )

    def hold_late_credit(self, purse: UUID) -> None:
        def hold(b: Book, now: datetime) -> None:
            j = b.selected(self.orders[0].job)
            if j.stage == "funded" and j.mint and not buyer.window_fits(b, now):
                j.stage = "held"
                j.reason = (
                    "Too little time to authorize a payment. Base credit retained."
                )

        with store.connect() as db:
            store.update(db, self.tenant, purse, hold)

    async def resume_unsent(self, http: httpx.AsyncClient) -> None:
        """Reopen a local signing failure only. No signer, burn or payment call."""
        order = self.orders[0]
        with store.connect() as db:
            ids, _, p = self.history(db)
            purse = self.purse(db)
            book = store.load(db, self.tenant, purse)
        j = book.selected(order.job)
        now = datetime.now(UTC)
        require(
            j.burn == ids["dispatch"]
            and book.policy == p
            and buyer.window_fits(book, now),
            "Original mandate unavailable",
        )
        previous = j.payment_valid_before
        nonce = order.nonce()
        book.resume_unsent(order.job, nonce, now)
        assert previous is not None
        testnet.verify_state(self.profile, p, spent=j.source_units, funded=True)
        # A locally aborted authorization header never left the process. Also
        # require its deadline to have passed on chain and a fresh unpaid offer.
        # An ambiguous external attempt instead requires finalized reconciliation.
        require(
            await buyer.quote(http, order)
            and await buyer.nonce_unused(http, order, previous, finalized=False),
            "Check the original order and authorization",
        )
        with store.connect() as db:
            store.update(
                db,
                self.tenant,
                purse,
                lambda b, t: b.resume_unsent(order.job, nonce, t),
            )

    async def advance(
        self, http: httpx.AsyncClient, action: str, sign: buyer.Sign | None = None
    ) -> None:
        status = self.status()
        require(
            action in ("purchase", "observe", "retrieve") and status["next"] == action,
            "No matching step. Check the saved trial.",
        )
        ids = status["intent_hashes"]
        if "dispatch" not in ids:
            tx = ids[STEPS[len(ids) - 1]]
            try:
                await receipts.source(http, tx)
            except receipts.Failed:
                self.outcome(tx, "failed")
            else:
                self.outcome(tx, "confirmed")
            return
        order = self.orders[0]
        with store.connect() as db:
            purse = self.purse(db)
            if action == "observe" and status["jobs"][0]["state"] == "funded":
                self.hold_late_credit(purse)
                return
            if action == "purchase":
                book = store.load(db, self.tenant, purse)
                testnet.verify_state(
                    self.profile,
                    book.policy,
                    spent=book.selected(order.job).source_units,
                    funded=True,
                )
            lease = store.claim(db, self.tenant, purse, job=order.job)
        if not lease:
            raise receipts.Pending("An existing worker still owns this step")
        if action == "observe" and lease[1] in ("burn_pending", "mint_pending"):
            try:
                await worker.observe(http, self.tenant, purse, lease)
            except receipts.Failed:
                self.outcome(ids["dispatch"], "failed")
                return
            if lease[1] == "burn_pending":
                self.outcome(ids["dispatch"], "confirmed")
            else:
                self.hold_late_credit(purse)
        elif action == "observe" and lease[1] == "payment_pending":
            await buyer.reconcile(http, self.tenant, purse, lease, order)
        elif action == "purchase" and sign and lease[1] == "funded":
            await buyer.purchase(http, self.tenant, purse, lease, order, sign)
        elif action == "retrieve" and sign and lease[1] == "paid":
            await buyer.deliver(http, self.tenant, purse, lease, order, sign)
        else:
            raise ValueError("No permitted transition")
