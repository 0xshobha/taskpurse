"""Verify the fixed treasury against its published deployment and live contract."""

import asyncio
import hashlib
from datetime import UTC, datetime
from typing import Literal

import httpx
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from stellar_sdk import (
    Address,
    InvokeHostFunction,
    Keypair,
    SorobanServer,
    TransactionEnvelope,
    scval,
    xdr,
)

from . import testnet
from .ledger import Json, money, require
from .receipts import ASSET, HORIZON, MESSENGER, STELLAR

router = APIRouter(prefix="/v1")
CONTRACT = "CBJTRQ6FEFLZGJA5ORV5QEJLZD4TG5W7ZAXHGYISEMAX2UG5LAYL5CZG"
DEPLOY = "f57d077d8c7f01dc4d85ff254f5ded5c473bd17a40abae425ab0c9955055e142"
UPLOAD = "20f607ced8662054f122c832e712e15041fa310a20bba2efa8771f53ecc5ef0a"
SHA256 = "3beb841e82fe9292b2e3df82d06fb6aa87f4d5191ae4487999cdafc9e27b830a"


class Mandate(BaseModel):
    contract: str
    owner: str
    agent: str
    recipient: str
    deployment: str
    ledger: int
    wasm_sha256: str
    expires: datetime
    cap: str
    protected_floor: str


class Treasury(Mandate):
    checked_at: datetime
    status: Literal["active", "paused", "expired", "revoked"]
    spent: str
    balance: str
    messenger_allowance: str


def signed_operation(tx: Json, expected: str, signer: str) -> InvokeHostFunction:
    envelope = TransactionEnvelope.from_xdr(tx["envelope_xdr"], testnet.PASSPHRASE)
    require(
        tx["successful"] is True
        and envelope.hash_hex() == tx["hash"] == expected
        and envelope.transaction.source.account_id == signer,
        "Unexpected transaction or source",
    )
    (sig,) = envelope.signatures
    Keypair.from_public_key(signer).verify(envelope.hash(), sig.signature)
    (op,) = envelope.transaction.operations
    if not isinstance(op, InvokeHostFunction) or op.source:
        raise ValueError("Unsupported operation")
    return op


def creation(tx: Json) -> tuple[Mandate, xdr.SCVal]:
    op = signed_operation(tx, DEPLOY, tx["source_account"])
    create = op.host_function.create_contract_v2
    if (
        not create
        or not create.contract_id_preimage.from_address
        or not create.executable.wasm_hash
    ):
        raise ValueError("Missing deployment identity")
    source = create.contract_id_preimage.from_address
    owner = Address.from_xdr_sc_address(source.address).address
    require(
        owner == tx["source_account"]
        and testnet.contract_id(owner, source.salt.uint256.hex()) == CONTRACT
        and create.executable.wasm_hash.hash.hex() == SHA256,
        "Unrelated deployment",
    )
    (init,) = create.constructor_args
    m = scval.from_struct(init)
    require(
        scval.from_address(m["owner"]).address == owner
        and scval.from_address(m["asset"]).address == ASSET
        and scval.from_address(m["messenger"]).address == MESSENGER,
        "Unexpected mandate",
    )
    return Mandate(
        contract=CONTRACT,
        owner=owner,
        agent=scval.from_address(m["agent"]).address,
        recipient="0x" + scval.from_bytes(m["recipient"])[12:].hex(),
        deployment=DEPLOY,
        ledger=tx["ledger"],
        wasm_sha256=SHA256,
        expires=datetime.fromtimestamp(scval.from_uint64(m["expires"]), UTC),
        cap=money(scval.from_int128(m["allowance"])),
        protected_floor=money(scval.from_int128(m["floor"])),
    ), init


def historical(upload: Json, deployment: Json) -> Mandate:
    """Verify the signed code and constructor without a live contract read."""
    mandate, _ = creation(deployment)
    wasm = signed_operation(upload, UPLOAD, mandate.owner).host_function.wasm
    require(
        wasm
        and hashlib.sha256(wasm).hexdigest() == mandate.wasm_sha256
        and upload["ledger"] < mandate.ledger,
        "The uploaded code does not match this deployment",
    )
    return mandate


def inspect(tx: Json) -> Treasury:
    mandate, init = creation(tx)
    server = SorobanServer(STELLAR)
    require(
        server.get_network().passphrase == testnet.PASSPHRASE
        and hashlib.sha256(server.get_contract_wasm(CONTRACT)).hexdigest() == SHA256,
        "Code does not match",
    )
    owner = mandate.owner
    state = scval.from_struct(testnet.read_value(owner, CONTRACT, "state", []))
    require(
        init.to_xdr_bytes() == state["mandate"].to_xdr_bytes(), "Unexpected mandate"
    )
    addr = scval.to_address(CONTRACT)
    balance = testnet.read_value(owner, ASSET, "balance", [addr])
    allowance = testnet.read_value(
        owner, ASSET, "allowance", [addr, scval.to_address(MESSENGER)]
    )
    now = datetime.now(UTC)
    return Treasury(
        **mandate.model_dump(),
        checked_at=now,
        status="revoked"
        if scval.from_bool(state["revoked"])
        else "expired"
        if now >= mandate.expires
        else "paused"
        if scval.from_bool(state["paused"])
        else "active",
        spent=money(scval.from_int128(state["spent"])),
        balance=money(scval.from_int128(balance)),
        messenger_allowance=money(scval.from_int128(allowance)),
    )


@router.get("/treasury")
async def current(request: Request) -> Treasury:
    """Check the recorded deployment, current Wasm, mandate, USDC balance and messenger allowance."""
    client: httpx.AsyncClient = request.app.state.http
    try:
        async with asyncio.timeout(30):
            response = await client.get(HORIZON + "/transactions/" + DEPLOY)
            return await asyncio.to_thread(inspect, response.raise_for_status().json())
    except Exception as exc:
        raise HTTPException(
            503,
            "Unable to verify this deployment against current Stellar Testnet records.",
        ) from exc
