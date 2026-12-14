"""One mandate, one balance snapshot and an append-only record of decisions.

The book owns only the funds assigned at creation. Raw RPC balance changes
cannot become spendable here. A matched receipt assigns a mint to one job.
"""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator

Money = Annotated[int, Field(strict=True, ge=0, le=10**14)]
Stage = Literal[
    "queued",
    "declined",
    "reserved",
    "burn_pending",
    "mint_pending",
    "funded",
    "held",
    "payment_pending",
    "paid",
    "delivered",
    "canceled",
]


class Policy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    treasury: str = Field(pattern="^([A-Z2-7]{56}|preview:[a-f0-9]{32})$")
    agent: str = Field(min_length=1, max_length=100)
    recipient: str = Field(pattern="^0x[0-9a-f]{40}$")
    seller: str = Field(pattern="^0x[0-9a-f]{40}$")
    stellar_units: Money
    source_allowance_units: Money | None = None
    floor_units: Money
    base_micro: Money
    period_micro: Money
    per_job_micro: Money
    max_fee_micro: Money
    max_fee_bps: int = Field(ge=0, le=10000, strict=True)
    expires: AwareDatetime

    @model_validator(mode="after")
    def check_bounds(self) -> "Policy":
        if (
            self.floor_units > self.stellar_units
            or (
                self.source_allowance_units is not None
                and self.source_allowance_units < self.per_job_micro * 10
            )
            or not self.max_fee_micro < self.per_job_micro <= self.period_micro
        ):
            raise ValueError("Invalid budget bounds")
        if (
            self.seller == self.recipient
            or int(self.recipient, 16) == 0
            or int(self.seller, 16) == 0
        ):
            raise ValueError("Distinct funded recipient and seller required")
        return self


class Bid(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    job: UUID
    scope: str = Field(min_length=1, max_length=128)
    seller: str = Field(pattern="^0x[0-9a-f]{40}$")
    priority: int = Field(ge=0, le=100, strict=True)
    expires: AwareDatetime
    price_micro: Money
    fee_micro: Money
    route: Literal["forward", "direct"]
    gas_reserved: bool = False


class BurnRecord(BaseModel):
    """Only the five public events needed to verify the transfer on restart."""

    ledger: int = Field(ge=1)
    events_json: str = Field(max_length=24000)


class UnsentIntent(BaseModel):
    nonce: str
    from_block: int
    valid_after: int
    valid_before: int


class Job(BaseModel):
    bid: Bid
    stage: Stage = "queued"
    version: int = 1
    reason: str = ""
    source_units: int = 0
    base_held: int = 0
    fee_micro: int = 0
    burn: str | None = None
    message: str | None = None
    source_record: BurnRecord | None = None
    bridge_nonce: str | None = None
    mint: str | None = None
    surplus_micro: Money = 0
    local_abort: UnsentIntent | None = None
    payment_nonce: str | None = None
    payment_start_block: int | None = None
    payment_valid_after: int | None = None
    payment_valid_before: int | None = None
    settlement: str | None = None
    digest: str | None = None

    @property
    def cost(self) -> int:
        return self.bid.price_micro + self.fee_micro - self.surplus_micro

    @property
    def missing(self) -> int:
        return self.bid.price_micro - self.base_held


class Book(BaseModel):
    policy: Policy
    status: Literal["active", "paused", "revoked"] = "active"
    version: int = 1
    jobs: list[Job]

    @model_validator(mode="after")
    def unique(self) -> "Book":
        if len({x.bid.job for x in self.jobs}) != len(self.jobs) or len(
            {x.bid.scope for x in self.jobs}
        ) != len(self.jobs):
            raise ValueError("Reuse the existing order for this scope")
        return self

    def selected(self, job: UUID) -> Job:
        for j in self.jobs:
            if job == j.bid.job:
                return j
        raise ValueError("Unknown job")

    @property
    def allocated(self) -> list[Job]:
        return [
            j for j in self.jobs if j.stage not in ("queued", "declined", "canceled")
        ]

    @property
    def free_source(self) -> int:
        return self.policy.stellar_units - sum(j.source_units for j in self.allocated)

    @property
    def free_base(self) -> int:
        return self.policy.base_micro - sum(j.base_held for j in self.allocated)

    @property
    def remaining(self) -> int:
        return self.policy.period_micro - sum(j.cost for j in self.allocated)

    def allocate(self, now: datetime) -> None:
        p = self.policy
        # Only work with no external intent can expire and release its reservation.
        released = False
        for j in self.jobs:
            unsent = j.stage == "reserved" or (
                j.stage == "funded" and not j.source_units
            )
            if (
                unsent
                and not j.burn
                and not j.payment_nonce
                and now >= min(p.expires, j.bid.expires)
            ):
                j.stage, j.reason = "canceled", "Quote expired before dispatch"
                released = True
            if j.stage == "funded" and j.mint and now >= p.expires:
                j.stage, j.reason = "held", "Policy expired after transfer"
        if released and self.status == "active" and now < p.expires:
            for j in self.jobs:
                if j.stage == "declined" and j.reason in (
                    "Protected reserve",
                    "Period limit",
                    "Treasury allowance",
                    "Insufficient Stellar balance",
                ):
                    j.stage, j.reason = "queued", ""
        for j in sorted(
            self.jobs, key=lambda x: (-x.bid.priority, x.bid.expires, x.bid.job)
        ):
            if j.stage != "queued":
                continue
            bid = j.bid
            existing = min(bid.price_micro, self.free_base)
            missing = bid.price_micro - existing
            fee = bid.fee_micro if missing else 0
            gross = (missing + fee) * 10
            price = bid.price_micro + fee
            reason = ""
            if self.status != "active" or self.version != j.version:
                reason = "Policy changed"
            elif now >= min(p.expires, bid.expires):
                reason = "Expired"
            elif p.seller != bid.seller:
                reason = "Seller outside policy"
            elif not bid.price_micro:
                reason = "Use the free result"
            elif (
                fee > p.max_fee_micro
                or fee * 10000 > bid.price_micro * p.max_fee_bps
                or fee * 10000 > missing * p.max_fee_bps
            ):
                reason = "Fee limit"
            elif price > p.per_job_micro:
                reason = "Job limit"
            elif price > self.remaining:
                reason = "Period limit"
            elif missing and bid.route == "direct" and not bid.gas_reserved:
                reason = "Direct relay needs a separate gas budget"
            elif (
                p.source_allowance_units is not None
                and p.stellar_units - self.free_source + gross
                > p.source_allowance_units
            ):
                reason = "Treasury allowance"
            elif self.free_source < gross:
                reason = "Insufficient Stellar balance"
            elif self.free_source - gross < p.floor_units:
                reason = "Protected reserve"
            if reason:
                j.stage = "declined"
                j.reason = reason
                continue
            j.source_units = gross
            j.base_held = existing
            j.fee_micro = fee
            j.stage = "reserved" if gross else "funded"

    def control(self, action: Literal["pause", "resume", "revoke"]) -> None:
        if self.status == "revoked":
            raise ValueError("Revocation is permanent")
        target = {"pause": "paused", "resume": "active", "revoke": "revoked"}[action]
        if self.status == target:
            return
        if action == "revoke":
            self.status = "revoked"
        elif action == "pause":
            self.status = "paused"
        else:
            self.status = "active"
        self.version += 1
        for j in self.jobs:
            if j.stage in ("queued", "reserved") or (
                j.stage == "funded" and j.source_units == 0
            ):
                j.stage = "canceled"
                j.reason = "Policy changed before dispatch"
            elif j.stage == "funded":
                j.stage = "held"
                j.reason = "Funds held after a policy change"
            elif j.stage in ("burn_pending", "mint_pending", "payment_pending"):
                j.reason = "Reconcile committed funds only"

    def check_terms(self, j: Job, bid: Bid, now: datetime) -> None:
        if (
            self.status != "active"
            or j.version != self.version
            or now >= min(bid.expires, self.policy.expires)
        ):
            raise ValueError("Policy inactive or quote expired")
        # A refreshed service offer cannot change what the bridge already cost.
        terms = j.bid.model_copy(update={"expires": bid.expires})
        if j.stage == "funded":
            terms = terms.model_copy(
                update={
                    "route": bid.route,
                    "fee_micro": bid.fee_micro,
                    "gas_reserved": bid.gas_reserved,
                }
            )
        if terms != bid:
            raise ValueError("Quote changed")

    def begin_burn(self, bid: Bid, tx: str, now: datetime) -> None:
        j = self.selected(bid.job)
        if j.stage != "reserved" or not tx or j.burn:
            raise ValueError("Burn unavailable")
        self.check_terms(j, bid, now)
        j.stage = "burn_pending"
        j.burn = tx

    def burned(
        self, job: UUID, tx: str, message: str, source_record: BurnRecord | None = None
    ) -> None:
        j = self.selected(job)
        if j.stage != "burn_pending" or j.burn != tx or not message:
            raise ValueError("Unexpected burn")
        j.stage = "mint_pending"
        j.message = message
        j.source_record = source_record

    def minted(self, job: UUID, message: str, tx: str, amount: int, nonce: str) -> None:
        j = self.selected(job)
        if (
            j.stage != "mint_pending"
            or j.message != message
            or not tx
            or not nonce
            or not j.missing <= amount <= j.missing + j.fee_micro
        ):
            raise ValueError("Mint does not cover this job")
        # A lower final fee is real leftover credit. Keep it outside free_base.
        j.surplus_micro = amount - j.missing
        if self.status != "active" or self.version != j.version:
            j.stage, j.reason = "held", "Funds held after a policy change"
        else:
            j.stage = "funded"
        j.mint = tx
        j.bridge_nonce = nonce

    def begin_payment(self, bid: Bid, nonce: str, now: datetime) -> None:
        j = self.selected(bid.job)
        if (
            j.stage != "funded"
            or not nonce
            or j.payment_nonce
            or (j.local_abort and nonce != j.local_abort.nonce)
        ):
            raise ValueError("Payment unavailable")
        self.check_terms(j, bid, now)
        j.stage = "payment_pending"
        j.payment_nonce = nonce

    def unpaid(self, job: UUID, nonce: str, *, expired: bool) -> None:
        j = self.selected(job)
        if j.stage != "payment_pending" or j.payment_nonce != nonce or j.settlement:
            raise ValueError("Not an unresolved authorization")
        # Local Base funds can be released. A completed bridge remains accounted for.
        j.stage = "held" if j.mint else "canceled"
        j.reason = "Authorization expired unused" if expired else "Payment was not sent"

    def resume_unsent(self, job: UUID, nonce: str, now: datetime) -> None:
        """Only the local, pre-send signing path can mark a payment unsent."""
        j = self.selected(job)
        if (
            j.stage != "held"
            or j.reason != "Payment was not sent"
            or j.local_abort
            or not j.mint
            or not j.bridge_nonce
            or j.payment_nonce != nonce
            or not nonce
            or j.settlement
            or j.payment_start_block is None
            or j.payment_valid_after is None
            or j.payment_valid_before is None
            or now.timestamp() < j.payment_valid_before
            or self.status != "active"
            or self.version != j.version
            or now >= self.policy.expires
        ):
            raise ValueError("No eligible unsent order")
        j.local_abort = UnsentIntent(
            nonce=nonce,
            from_block=j.payment_start_block,
            valid_after=j.payment_valid_after,
            valid_before=j.payment_valid_before,
        )
        j.payment_nonce = None
        j.payment_start_block = j.payment_valid_after = j.payment_valid_before = None
        j.stage, j.reason = "funded", ""

    def settled(self, job: UUID, nonce: str, receipt: str) -> None:
        j = self.selected(job)
        if j.stage != "payment_pending" or nonce != j.payment_nonce or not receipt:
            raise ValueError("Unexpected settlement")
        j.stage = "paid"
        j.settlement = receipt
        j.reason = "Payment confirmed, answer missing"

    def delivered(self, job: UUID, digest: str) -> None:
        j = self.selected(job)
        if j.stage != "paid" or len(digest) != 64:
            raise ValueError("Delivery does not match a paid order")
        j.stage = "delivered"
        j.digest = digest
        j.reason = ""
