"""Read-only transfer reconciliation for the web, local agents and the CLI."""

import asyncio
from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID

import httpx
from eth_abi.exceptions import DecodingError
from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator

from . import receipts
from .dispatch import BURN, JOB, job_key
from .ledger import Json, money, require

router = APIRouter(prefix="/v1/transfers")
Burn = Annotated[str, Field(pattern=r"^(recorded|[0-9a-fA-F]{64})$")]
Address = Annotated[str, Field(pattern=r"^0x[0-9a-fA-F]{40}$")]
Amount = Annotated[str, Field(pattern=r"^[0-9]{1,32}(\.[0-9]{1,6})?$")]
Stage = Literal["stellar", "circle", "base", "complete"]
Status = Literal[
    "confirmed",
    "exception",
    "not_found",
    "failed",
    "unsupported",
    "awaiting_circle",
    "awaiting_mint",
    "awaiting_finality",
    "conflict",
    "unavailable",
]
Difference = Literal["recipient", "credit", "debit"]


def micro(usdc: str) -> int:
    whole, _, digits = usdc.partition(".")
    return int(whole) * 1_000_000 + int(digits.ljust(6, "0"))


def decimal_usdc(value: int) -> str:
    return money(value * 10)[:-1]


class Instructions(BaseModel):
    """Only the hash goes to providers. Expectations are optional decimal strings."""

    model_config = ConfigDict(extra="forbid")
    burn: Burn
    recipient: Address | None = None
    credit_usdc: Amount | None = None
    max_debit_usdc: Amount | None = None

    @field_validator("credit_usdc", "max_debit_usdc")
    @classmethod
    def positive(cls, value: str | None) -> str | None:
        if value is not None and not 0 < micro(value) * 10 < 2**127:
            raise ValueError("Use a positive USDC amount within the Stellar range.")
        return value

    @field_validator("recipient")
    @classmethod
    def nonzero(cls, value: str | None) -> str | None:
        if value and int(value, 16) == 0:
            raise ValueError("Use a nonzero Base address.")
        return value.lower() if value else None

    def resolve(self) -> "Instructions":
        # These are the operator's original instructions, never a lookup result.
        if self.burn == "recorded" and not any(
            (self.recipient, self.credit_usdc, self.max_debit_usdc)
        ):
            return Instructions(
                burn=BURN,
                recipient="0x32e75afd623a2203876aca849099898e7869b2ab",
                credit_usdc="0.60",
                max_debit_usdc="0.66",
            )
        return self.model_copy(
            update={"burn": BURN if self.burn == "recorded" else self.burn.lower()}
        )

    def compare(self, transfer: receipts.Transfer) -> list[Difference]:
        differences: list[Difference] = []
        if self.recipient and self.recipient != transfer.recipient:
            differences.append("recipient")
        if self.credit_usdc and micro(self.credit_usdc) != transfer.net_micro:
            differences.append("credit")
        if self.max_debit_usdc and micro(self.max_debit_usdc) < transfer.gross_micro:
            differences.append("debit")
        return differences


class Credit(BaseModel):
    """Amounts stay exact even for transfers above JavaScript's safe integer range."""

    recipient: str
    depositor: str
    debit_usdc: str
    fee_usdc: str
    fee_limit_usdc: str
    credit_usdc: str
    route: Literal["forward", "direct"]
    block: int
    message_nonce: str

    @classmethod
    def from_transfer(cls, t: receipts.Transfer) -> "Credit":
        return cls(
            recipient=t.recipient,
            depositor=t.depositor,
            route=t.route,
            block=t.block,
            message_nonce=t.nonce,
            debit_usdc=decimal_usdc(t.gross_micro),
            fee_usdc=decimal_usdc(t.fee_micro),
            fee_limit_usdc=decimal_usdc(t.max_fee_micro),
            credit_usdc=decimal_usdc(t.net_micro),
        )


class Review(BaseModel):
    """Only a finalized, reconciled mint populates credit. No seller payment is inferred."""

    instructions: Instructions
    checked_at: datetime
    recorded: bool
    job: UUID | None
    status: Status
    stage: Stage
    guidance: str
    retryable: bool
    stellar_url: str
    circle_url: str
    base_url: str | None
    ledger: int | None
    mint: str | None
    credit: Credit | None
    differences: list[Difference]


def linked_job(tx: Json, transfer: receipts.Transfer) -> UUID | None:
    if transfer.burn != BURN:
        return None
    events = tx["resultMetaJson"]["v4"]["operations"][0]["events"]
    dispatch = receipts.contract_event(events, transfer.depositor, "dispatched")
    require(
        dispatch["topics"][1] == {"bytes": job_key(JOB).hex()}
        and receipts.fields(dispatch)["gross"]
        == {"i128": str(transfer.gross_micro * 10)},
        "The recorded job does not match the committed dispatch",
    )
    return JOB


async def review(http: httpx.AsyncClient, instructions: Instructions) -> Review:
    expected = instructions.resolve()
    burn = expected.burn
    stage: Stage = "stellar"
    ledger: int | None = None
    mint: str | None = None
    job: UUID | None = None

    def result(
        status: Status,
        guidance: str,
        *,
        retry: bool = False,
        credit: Credit | None = None,
        differences: list[Difference] | None = None,
    ) -> Review:
        return Review(
            instructions=expected,
            checked_at=datetime.now(UTC),
            recorded=burn == BURN,
            job=job,
            status=status,
            stage=stage,
            guidance=guidance,
            retryable=retry,
            stellar_url=f"{receipts.HORIZON}/transactions/{burn}",
            circle_url=f"{receipts.IRIS}?transactionHash={burn}",
            base_url=f"https://sepolia.basescan.org/tx/{mint}" if mint else None,
            ledger=ledger,
            mint=mint,
            credit=credit,
            differences=differences or [],
        )

    try:
        async with asyncio.timeout(26):
            tx = await receipts.public_source(http, burn)
            ledger = int(tx["ledger"])
            receipts.check_route(tx)
            stage = "circle"
            message = await receipts.message(http, burn)
            stage = "base"
            mint = receipts.mint_hash(message)
            receipt = await receipts.base_receipt(http, mint)
            transfer = receipts.reconcile(tx, message, receipt)
            credit = Credit.from_transfer(transfer)
            job = linked_job(tx, transfer)
            differences = expected.compare(transfer)
            stage = "complete"
            if differences:
                return result(
                    "exception",
                    "The transfer finalized, but the instructions differ. Review the differences before releasing work.",
                    credit=credit,
                    differences=differences,
                )
            checks = [
                name
                for name, value in (
                    ("recipient", expected.recipient),
                    ("net credit", expected.credit_usdc),
                    ("debit limit", expected.max_debit_usdc),
                )
                if value is not None
            ]
            summary = (
                "Checked " + ", ".join(checks) + "."
                if checks
                else "No instructions supplied."
            )
            return result(
                "confirmed",
                summary + " Seller payment unchecked.",
                credit=credit,
            )
    except receipts.MissingHistory as exc:
        return result(
            "not_found",
            f"{exc}. Check the hash and date. Recent records can lag and older records can expire. This does not establish failure.",
            retry=True,
        )
    except receipts.Failed:
        return result(
            "failed",
            "Stellar RPC and Horizon both report a failed transaction. Check the source operation.",
        )
    except receipts.Unsupported:
        return result(
            "unsupported",
            "Use a single standard Circle USDC burn from Stellar Testnet to Base Sepolia. A treasury deposit is a separate operation.",
        )
    except receipts.AwaitFinality:
        return result(
            "awaiting_finality",
            "Base has a receipt. Wait for the finalized block before relying on the credit.",
            retry=True,
        )
    except receipts.AwaitReceipt:
        return result(
            "awaiting_mint",
            (
                "Base has no receipt for this mint hash yet."
                if mint
                else "Circle has no destination hash yet."
            )
            + " Recheck the original burn.",
            retry=True,
        )
    except receipts.Pending:
        if stage == "circle":
            return result(
                "awaiting_circle",
                "Circle has no complete message yet. Recheck the same burn without sending again.",
                retry=True,
            )
        return result(
            "unavailable",
            "A network read was inconclusive. Retry the same hash.",
            retry=True,
        )
    except (httpx.HTTPError, TimeoutError, OSError):
        return result(
            "unavailable",
            "A public source is unavailable. Retry the same hash. No funds moved during this check.",
            retry=True,
        )
    except (
        IndexError,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        OverflowError,
        DecodingError,
    ):
        return result(
            "conflict",
            "The records cannot establish an exact match. Compare the public sources before relying on this transfer.",
        )


@router.post("/check")
async def check_transfer(request: Request, instructions: Instructions) -> Review:
    """Read public testnet records. Inspect status, not just HTTP 200. Passing only 'recorded' uses Nightshift's original instructions."""
    return await review(request.app.state.http, instructions)


def main() -> None:
    """A database-free, machine-readable check for local scripts."""
    import argparse

    from pydantic import ValidationError

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("burn", help="Stellar Testnet burn hash or 'recorded'")
    parser.add_argument("--recipient", help="expected Base Sepolia address")
    parser.add_argument("--credit-usdc", help="exact net credit")
    parser.add_argument("--max-debit-usdc", help="maximum debit including Circle fees")
    try:
        instructions = Instructions(**vars(parser.parse_args()))
    except ValidationError:
        parser.error(
            "Check the public hash, recipient and positive USDC amounts (up to six decimal places)."
        )

    async def read() -> Review:
        async with httpx.AsyncClient(timeout=12) as http:
            return await review(http, instructions)

    result = asyncio.run(read())
    print(result.model_dump_json(indent=2))
    if result.status != "confirmed":
        raise SystemExit(3 if result.retryable else 1)


if __name__ == "__main__":
    main()
