"""Decode successful operation events and independently account for pool cash."""

import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel

Pool = Literal["fixed", "yieldblox"]
POOLS = {
    "fixed": "CAJJZSGMMM3PD7N33TAPHGBUGTB43OC73HVIK2L2G6BNGGGYOSSYBXBD",
    "yieldblox": "CCCCIQSDILITHMM7PBSLVDT5MISSY7R26MNZXCX4H7J5JQ5FPIYOGYFS",
}
USDC = "CCW67TSZV3SSS2HXMBQ5JFGCKJNXKZM7UQUWUZPUTHXSTZLEO7SJMI75"
FLOWS = {
    "supply": 1,
    "supply_collateral": 1,
    "repay": 1,
    "borrow": -1,
    "flash_loan": -1,
    "withdraw": -1,
    "withdraw_collateral": -1,
}
Json = dict[str, Any]


class Gap(ValueError):
    """The archive cannot substantiate the requested interval."""


def require(valid: object, message: str) -> None:
    if not valid:
        raise Gap(message)


def amount(v: Json) -> int:
    raw = v["i128"]
    require(
        isinstance(raw, str) and re.fullmatch(r"[0-9]{1,39}", raw),
        "Invalid USDC quantity",
    )
    require(int(raw) < 2**127, "Invalid signed i128")
    return int(raw)


def money(raw: int) -> str:
    whole, unit = divmod(abs(raw), 10_000_000)
    return f"{'-' if raw < 0 else ''}{whole}.{unit:07d}"


class Entry(BaseModel):
    action: str
    amount: str
    position: str | None = None


class Movement(BaseModel):
    tx: str
    ledger: int
    entries: list[Entry]
    gross_in: str
    gross_out: str
    transfers: str
    cash_delta: str
    residual: str
    before: str | None
    after: str | None


class Header(BaseModel):
    sequence: int
    hash: str
    previous: str
    closed_at: datetime
    transactions: int


class Totals(BaseModel):
    action: str
    count: int
    amount: str


class Result(BaseModel):
    network: Literal["Stellar public network"] = "Stellar public network"
    pool: Pool
    contract: str
    asset: str = USDC
    start: int
    end: int
    headers: list[Header]
    checked_at: datetime
    status: Literal["reconciled", "unexplained", "quiet"]
    cash_delta: str
    cash_before: str | None
    cash_after: str | None
    residual: str
    unmatched_transactions: int
    withdrawals: int
    withdrawal_positions: int
    recipients: int
    actions: list[Totals]
    movements: list[Movement]
    decision: Literal["free", "review"]
    finding: str


def pool_key(k: Json, pool: str) -> bool:
    if k.get("contract") != USDC or k["key"] == "ledger_key_contract_instance":
        return False
    vec = k["key"].get("vec", [])
    return bool(
        len(vec) == 2
        and vec[0] == {"symbol": "Balance"}
        and vec[1] == {"address": pool}
    )


def cash_change(changes: list[Json], pool: str) -> tuple[int, int] | None:
    old = new = None
    for change in changes:
        kind, row = next(iter(change.items()))
        if kind == "removed":
            require(
                not pool_key(row.get("contract_data", {}), pool),
                "Pool balance entry removed",
            )
            continue
        cd = row["data"].get("contract_data", {})
        if not pool_key(cd, pool):
            continue
        values = [
            el["val"] for el in cd["val"]["map"] if el["key"] == {"symbol": "amount"}
        ]
        require(len(values) == 1, "Unknown pool balance encoding")
        value = amount(values[0])
        if kind == "state":
            require(old is None, "Duplicate opening balance")
            old = value
        elif kind in ("created", "updated"):
            require(new is None, "Duplicate closing balance")
            if kind == "created":
                require(old is None, "Inconsistent account creation")
                old = 0
            new = value
        else:
            raise Gap("Unsupported balance change")
    if old is None and new is None:
        return None
    if old is None or new is None:
        raise Gap("Missing side of a pool balance change")
    return old, new


@dataclass
class Accounting:
    moves: list[Movement] = field(default_factory=list)
    sent_to: set[str] = field(default_factory=set)
    positions: set[str] = field(default_factory=set)
    counts: Counter[str] = field(default_factory=Counter)
    values: Counter[str] = field(default_factory=Counter)
    initial: int | None = None
    current: int | None = None
    inflow: int = 0
    outflow: int = 0
    difference: int = 0
    unassigned: int = 0
    unmatched: int = 0
    seen: set[str] = field(default_factory=set)

    def transaction(self, pool: str, seq: int, tx: str, ops: list[Json]) -> None:
        entries: list[Entry] = []
        predicted = incoming = outgoing = 0
        first = last = None
        for op in ops:
            change = cash_change(op["changes"], pool)
            if change:
                old, new = change
                require(
                    self.current is None or old == self.current,
                    "Discontinuous USDC balance",
                )
                if self.initial is None:
                    self.initial = old
                if first is None:
                    first = old
                last = self.current = new
            for event in op["events"]:
                contract = event["contract_id"]
                if contract not in (pool, USDC) or event["type"] != "contract":
                    continue
                body = event["body"]["v0"]
                topics, data = body["topics"], body["data"]
                name = topics[0].get("symbol")
                addresses = [t.get("address") for t in topics]
                if contract == USDC:
                    if pool not in addresses:
                        continue
                    if name in ("approve", "set_authorized"):
                        continue
                    require(
                        name == "transfer" and len(topics) >= 3,
                        "Unsupported USDC event",
                    )
                    sender, receiver = addresses[1:3]
                    require(
                        sender and receiver and pool in (sender, receiver),
                        "Invalid transfer",
                    )
                    raw = amount(data)
                    if receiver == pool and sender != pool:
                        incoming += raw
                    if sender == pool and receiver != pool and raw:
                        outgoing += raw
                        self.sent_to.add(receiver)
                    continue
                position = None
                if name == "fill_auction" and topics[1].get("u32") == 2:
                    auction = data["vec"][2]["map"]
                    lot = next(
                        (
                            v["val"]["map"]
                            for v in auction
                            if v["key"] == {"symbol": "lot"}
                        ),
                        None,
                    )
                    if lot is None:
                        raise Gap("Missing auction lot")
                    signed = -sum(
                        amount(v["val"]) for v in lot if v["key"] == {"address": USDC}
                    )
                    if not signed:
                        continue
                    name = "interest_auction"
                elif USDC in addresses:
                    if name in (
                        "gulp",
                        "bad_debt",
                        "defaulted_debt",
                        "cancel_set_reserve",
                        "queue_set_reserve",
                    ):
                        continue
                    require(
                        name in FLOWS and addresses[1] == USDC, "Unknown pool action"
                    )
                    signed = FLOWS[name] * amount(data["vec"][0])
                    position = topics[2]["address"]
                    if name in ("withdraw", "withdraw_collateral"):
                        self.positions.add(position)
                else:
                    continue
                predicted += signed
                self.values[name] += signed
                self.counts[name] += 1
                entries.append(
                    Entry(action=name, position=position, amount=money(signed))
                )
        observed = 0 if first is None or last is None else last - first
        transfers = incoming - outgoing
        self.inflow += incoming
        self.outflow += outgoing
        require(transfers == observed, "Transfers and account changes disagree")
        if not entries and not incoming and not outgoing and first is None:
            return
        residual = observed - predicted
        self.unmatched += int(
            residual != 0 or (not entries and (incoming > 0 or outgoing > 0))
        )
        self.difference += observed
        self.unassigned += residual
        self.moves.append(
            Movement(
                tx=tx,
                ledger=seq,
                entries=entries,
                gross_in=money(incoming),
                gross_out=money(outgoing),
                transfers=money(transfers),
                cash_delta=money(observed),
                residual=money(residual),
                before=money(first) if first is not None else None,
                after=money(last) if last is not None else None,
            )
        )

    def ledger(self, doc: Json, horizon: Json, pool: str, sequence: int) -> Header:
        meta = doc["metadataJson"]["v2"]
        hdr = doc["headerJson"]
        records = meta["tx_processing"]
        closed = datetime.fromtimestamp(int(doc["ledgerCloseTime"]), UTC)
        require(
            hdr == meta["ledger_header"]
            and doc["hash"] == horizon["hash"] == hdr["hash"]
            and hdr["header"]["previous_ledger_hash"] == horizon["prev_hash"],
            "Archive and Horizon hashes disagree",
        )
        require(
            sequence
            == doc["sequence"]
            == horizon["sequence"]
            == hdr["header"]["ledger_seq"]
            and closed == datetime.fromisoformat(horizon["closed_at"]),
            "Unexpected ledger number or time",
        )
        require(
            len(records)
            == horizon["successful_transaction_count"]
            + horizon["failed_transaction_count"],
            "Incomplete transaction list",
        )
        success = operations = 0
        for record in records:
            tx = record["result"]["transaction_hash"]
            require(
                re.fullmatch("[0-9a-f]{64}", tx) and tx not in self.seen,
                "Invalid or repeated transaction",
            )
            self.seen.add(tx)
            result = record["result"]["result"]["result"]
            if "tx_fee_bump_inner_success" in result:
                result = result["tx_fee_bump_inner_success"]["result"]["result"]
            if "tx_success" not in result:
                continue
            success += 1
            ops = record["tx_apply_processing"]["v4"]["operations"]
            require(
                len(result["tx_success"]) == len(ops), "Missing successful operation"
            )
            operations += len(ops)
            self.transaction(pool, sequence, tx, ops)
        require(
            success == horizon["successful_transaction_count"]
            and operations == horizon["operation_count"],
            "Operation counts differ from Horizon",
        )
        return Header(
            sequence=sequence,
            hash=doc["hash"],
            previous=horizon["prev_hash"],
            closed_at=closed,
            transactions=len(records),
        )

    def result(self, pool: Pool, headers: list[Header]) -> Result:
        require(headers, "No ledger coverage")
        for previous, current in zip(headers, headers[1:], strict=False):
            require(
                previous.hash == current.previous
                and current.sequence == previous.sequence + 1,
                "Missing or contradictory ledger",
            )
        groups = [
            Totals(action=k, count=self.counts[k], amount=money(v))
            for k, v in sorted(self.values.items(), key=lambda x: -abs(x[1]))
        ]
        count = self.counts["withdraw"] + self.counts["withdraw_collateral"]
        n = len(self.positions)
        if self.unmatched:
            finding = "Some cash movements remain unexplained. Check the differences by transaction before attributing them."
        elif not self.moves:
            finding = (
                "No USDC movement or matching pool action appeared in this interval."
            )
        elif count and count > n:
            finding = f"{count} withdrawals came from {n} position{'s' if n != 1 else ''}. Addresses alone cannot tell us how many people left."
        elif self.inflow and self.outflow:
            finding = (
                "Cash moved both ways"
                + (" in one transaction." if len(self.moves) == 1 else ".")
                + " The net change alone hides that activity."
            )
        elif (
            len(groups) > 1
            and any(v < 0 for v in self.values.values())
            and any(v > 0 for v in self.values.values())
        ):
            finding = "Opposing pool actions settled together. Only the net amount is reflected in pool cash."
        elif len(groups) == 1 and groups[0].action == "repay":
            finding = "Repayment explains the increase. This ledger evidence shows no new supply."
        elif groups:
            finding = (
                "The largest contribution came from "
                + groups[0].action.replace("_", " ")
                + "."
            )
        else:
            finding = "The observed balance stayed level."
        return Result(
            pool=pool,
            contract=POOLS[pool],
            headers=headers,
            start=headers[0].sequence,
            end=headers[-1].sequence + 1,
            checked_at=datetime.now(UTC),
            status="unexplained"
            if self.unmatched
            else "reconciled"
            if self.moves
            else "quiet",
            cash_delta=money(self.difference),
            cash_before=money(self.initial) if self.initial is not None else None,
            cash_after=money(self.current) if self.current is not None else None,
            residual=money(self.unassigned),
            unmatched_transactions=self.unmatched,
            withdrawals=count,
            withdrawal_positions=n,
            recipients=len(self.sent_to),
            actions=groups,
            movements=self.moves,
            decision="review" if self.unmatched else "free",
            finding=finding,
        )
