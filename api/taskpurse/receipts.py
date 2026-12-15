"""Read-only CCTP v2 and USDC accounting for Stellar Testnet → Base Sepolia.

No relay, signing or arbitrary RPC endpoint is exposed here. A successful
MessageReceived in a finalized block establishes acceptance by the transmitter.
"""

import asyncio
import re
from datetime import UTC, datetime
from typing import Any, Literal

import httpx
from eth_abi.abi import decode, encode
from eth_abi.exceptions import DecodingError
from eth_hash.auto import keccak
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from stellar_sdk import StrKey

from .dispatch import BURN, recorded_events
from .ledger import Gap, Json, require
from .pricing import BASE_USDC

STELLAR = "https://soroban-testnet.stellar.org"
HORIZON = "https://horizon-testnet.stellar.org"
BASE = "https://sepolia.base.org"
IRIS = "https://iris-api-sandbox.circle.com/v2/messages/27"
MESSENGER = "CDNG7HXAPBWICI2E3AUBP3YZWZELJLYSB6F5CC7WLDTLTHVM74SLRTHP"
TRANSMITTER = "CBJ6MTCKKZG73PMDZCJMSFRD7DQEMI4FKDH7CGDSV4W6FHCRBCQAVVJY"
ASSET = "CBIELTK6YBZJU5UP2WWQEUCYKLPU6AUNZ2BQ4WWFEIE3USCIHMXQDAMA"
TOKEN_MESSENGER = "0x8fe6b999dc680ccfdd5bf7eb0974218be2542daa"
MESSAGE_TRANSMITTER = "0xe737e5cebeeba77efe34d4aa090756590b1ce275"
HOOK = b"cctp-forward".ljust(32, b"\x00")
ZERO = bytes(32)
router = APIRouter(prefix="/v1")


class Mint(BaseModel):
    minted: str
    block: int
    nonce: str
    depositor: str
    recipient: str
    gross_micro: int
    max_fee_micro: int
    fee_micro: int
    net_micro: int
    route: Literal["forward", "direct"]
    checked_at: datetime


class Transfer(Mint):
    burn: str
    ledger: int


class Failed(Gap):
    """Both public sources confirm a failed Stellar transaction."""


class Pending(Exception):
    pass


class MissingHistory(Pending):
    """At least one required Stellar history source has no record."""


class AwaitReceipt(Pending):
    """A mint hash exists but Base has not supplied a receipt."""


class AwaitFinality(Pending):
    """The Base receipt is beyond the finalized head."""


class Unsupported(Gap):
    """The source lacks one supported USDC burn to Base Sepolia."""


def word(s: str) -> bytes:
    require(re.fullmatch("0x[0-9a-fA-F]{40}", s), "Invalid Base address")
    return bytes.fromhex(s[2:]).rjust(32, b"\x00")


def raw(s: str) -> bytes:
    require(s.startswith("0x"), "Missing hex prefix")
    return bytes.fromhex(s[2:])


def payload(address: str) -> bytes:
    if address.startswith("G"):
        return StrKey.decode_ed25519_public_key(address)
    return StrKey.decode_contract(address)


def contract_event(events: list[Json], contract: str, kind: str) -> Json:
    (event,) = [
        e["body"]["v0"]
        for e in events
        if e["type"] == "contract"
        and e["contract_id"] == contract
        and e["body"]["v0"]["topics"][0] == {"symbol": kind}
    ]
    return dict(event)


def fields(body: Json) -> Json:
    data = body["data"]["map"]
    values = {item["key"]["symbol"]: item["val"] for item in data}
    require(len(data) == len(values), "Repeated event field")
    return values


def log_entries(receipt: Json, address: str, signature: str) -> list[Json]:
    topic = "0x" + keccak(signature.encode()).hex()
    return [
        entry
        for entry in receipt["logs"]
        if entry["address"].lower() == address.lower()
        and entry["topics"]
        and entry["topics"][0] == topic
        and not entry.get("removed", False)
        and entry["transactionHash"] == receipt["transactionHash"]
        and entry["blockHash"] == receipt["blockHash"]
    ]


def transfer(receipt: Json, sender: bytes, to: bytes, amount: int) -> None:
    sent = [
        entry
        for entry in log_entries(
            receipt, BASE_USDC, "Transfer(address,address,uint256)"
        )
        if [raw(t) for t in entry["topics"][1:]] == [sender, to]
    ]
    require(
        len(sent) == 1 and raw(sent[0]["data"]) == amount.to_bytes(32),
        "Wrong USDC transfer",
    )


def payment(receipt: Json, payer: str, payee: str, nonce: bytes, amount: int) -> None:
    """Match an exact EIP-3009 payment and its USDC transfer in one successful receipt."""
    require(
        receipt["status"] == "0x1" and amount > 0 and len(nonce) == 32,
        "Missing settlement",
    )
    (used,) = log_entries(receipt, BASE_USDC, "AuthorizationUsed(address,bytes32)")
    require(
        [raw(t) for t in used["topics"][1:]] == [word(payer), nonce],
        "Wrong payment authorization",
    )
    require(
        not log_entries(receipt, BASE_USDC, "AuthorizationCanceled(address,bytes32)"),
        "Canceled authorization",
    )
    transfer(receipt, word(payer), word(payee), amount)


def reconcile(tx: Json, attested: Json, receipt: Json) -> Transfer:
    require(
        tx["status"] == "SUCCESS" and receipt["status"] == "0x1",
        "Unsuccessful transaction",
    )
    events = [
        event
        for op in tx["resultMetaJson"]["v4"]["operations"]
        for event in op["events"]
    ]
    deposit = contract_event(events, MESSENGER, "deposit_for_burn")
    sent = contract_event(events, TRANSMITTER, "message_sent")
    pull = contract_event(events, ASSET, "transfer")
    burn = contract_event(events, ASSET, "burn")
    depositor = deposit["topics"][2]["address"]
    require(
        deposit["topics"][1] == {"address": ASSET}
        and deposit["topics"][3] == {"u32": 2000},
        "Unexpected source asset or finality",
    )
    values = fields(deposit)
    original = bytes.fromhex(fields(sent)["message"]["bytes"])
    mint = attested_mint(attested, receipt, depositor)
    msg = raw(attested["message"])
    require(len(msg) == len(original), "Unexpected message length")
    require(
        all(
            msg[a:b] == original[a:b]
            for a, b in [(0, 12), (44, 144), (148, 312), (376, None)]
        ),
        "Attestation does not match source bytes",
    )
    require(
        original[12:44] == ZERO
        and original[144:148] == bytes(4)
        and original[312:376] == bytes(64),
        "Unexpected source initialization",
    )
    gross, cap, recipient = mint.gross_micro, mint.max_fee_micro, word(mint.recipient)
    require(
        values["destination_domain"]["u32"] == 6
        and values["mint_recipient"]["bytes"] == recipient.hex()
        and values["destination_caller"]["bytes"] == ZERO.hex()
        and values["destination_token_messenger"]["bytes"] == msg[76:108].hex(),
        "Destination mismatch",
    )
    require(
        values["amount"]["i128"] == str(gross)
        and values["max_fee"]["i128"] == str(cap)
        and values["hook_data"]["bytes"] == msg[376:].hex(),
        "Deposit terms mismatch",
    )
    require(
        pull["topics"][1:3] == [{"address": depositor}, {"address": MESSENGER}]
        and burn["topics"][1] == {"address": MESSENGER}
        and pull["data"] == burn["data"] == {"i128": str(gross * 10)},
        "Stellar debit does not reconcile",
    )
    return Transfer(burn=tx["txHash"], ledger=tx["ledger"], **mint.model_dump())


def attested_mint(attested: Json, receipt: Json, depositor: str) -> Mint:
    """Match a Circle message to the Base logs. This alone cannot prove a Stellar burn."""
    require(receipt["status"] == "0x1", "Unsuccessful mint")
    msg = raw(attested["message"])
    require(
        attested["status"] == "complete" and attested["cctpVersion"] == 2,
        "Incomplete attestation",
    )
    require(
        msg[376:] in (b"", HOOK) and len(msg) >= 376,
        "Unknown CCTP message length or hook",
    )
    require(
        msg[:12] == bytes.fromhex("000000010000001b00000006")
        and msg[148:152] == (1).to_bytes(4),
        "Unsupported route or version",
    )
    nonce = msg[12:44]
    require(nonce != ZERO and nonce == raw(attested["eventNonce"]), "Nonce mismatch")
    require(
        msg[44:76] == payload(MESSENGER)
        and msg[76:108] == word(TOKEN_MESSENGER)
        and msg[108:140] == ZERO,
        "Wrong messenger or caller",
    )
    require(
        int.from_bytes(msg[140:144]) == int.from_bytes(msg[144:148]) == 2000,
        "Finality mismatch",
    )
    require(
        msg[152:184] == payload(ASSET) and msg[248:280] == payload(depositor),
        "Wrong token or depositor",
    )
    recipient = msg[184:216]
    require(
        recipient[:12] == bytes(12) and recipient != ZERO,
        "Wrong destination address format",
    )
    gross, cap, fee, expiry = [
        int.from_bytes(msg[i : i + 32]) for i in (216, 280, 312, 344)
    ]
    block = int(receipt["blockNumber"], 16)
    require(
        0 <= fee <= cap < gross and (expiry == 0 or block < expiry),
        "Fee or expiration invalid",
    )
    net = gross - fee
    for name in ("destinationMintTxHash", "forwardTxHash"):
        if attested.get(name):
            require(
                attested[name].lower() == receipt["transactionHash"].lower(),
                "Destination hash mismatch",
            )
    (received,) = log_entries(
        receipt,
        MESSAGE_TRANSMITTER,
        "MessageReceived(address,uint32,bytes32,bytes32,uint32,bytes)",
    )
    require(
        [raw(t) for t in received["topics"][2:]] == [nonce, (2000).to_bytes(32)],
        "Receipt nonce or finality mismatch",
    )
    types = ["uint32", "bytes32", "bytes"]
    require(
        raw(received["data"]) == encode(types, [27, msg[44:76], msg[148:]]),
        "Wrong message body",
    )
    (minted,) = log_entries(
        receipt, TOKEN_MESSENGER, "MintAndWithdraw(address,uint256,address,uint256)"
    )
    require(
        [raw(t) for t in minted["topics"][1:]] == [recipient, word(BASE_USDC)]
        and decode(["uint256", "uint256"], raw(minted["data"])) == (net, fee),
        "Mint or fee mismatch",
    )
    transfer(receipt, ZERO, recipient, net)
    return Mint(
        minted=receipt["transactionHash"],
        block=block,
        nonce=attested["eventNonce"],
        depositor=depositor,
        recipient="0x" + recipient[12:].hex(),
        gross_micro=gross,
        max_fee_micro=cap,
        fee_micro=fee,
        net_micro=net,
        route="forward" if msg[376:] else "direct",
        checked_at=datetime.now(UTC),
    )


async def rpc(
    http: httpx.AsyncClient, url: str, method: str, params: dict[str, Any] | list[Any]
) -> Any:
    response = await http.post(
        url, json={"jsonrpc": "2.0", "method": method, "params": params, "id": 1}
    )
    response.raise_for_status()
    data = response.json()
    if "result" not in data:
        raise Pending("RPC cannot establish this transaction yet")
    return data["result"]


async def base_receipt(http: httpx.AsyncClient, tx: str) -> Json:
    require(re.fullmatch("0x[0-9a-fA-F]{64}", tx), "Invalid Base hash")
    chain, r, head = await asyncio.gather(
        rpc(http, BASE, "eth_chainId", []),
        rpc(http, BASE, "eth_getTransactionReceipt", [tx]),
        rpc(http, BASE, "eth_getBlockByNumber", ["finalized", False]),
    )
    require(int(chain, 16) == 84532, "Unexpected network")
    if not r:
        raise AwaitReceipt("Waiting for a Base Sepolia receipt")
    if not head:
        raise Pending("Base Sepolia finality is unavailable")
    if int(r["blockNumber"], 16) > int(head["number"], 16):
        raise AwaitFinality("Waiting for a finalized Base Sepolia receipt")
    canonical = await rpc(http, BASE, "eth_getBlockByNumber", [r["blockNumber"], False])
    if not canonical:
        raise Pending("Canonical Base block is unavailable")
    require(
        r["transactionHash"].lower() == tx.lower()
        and r["status"] == "0x1"
        and canonical["hash"] == r["blockHash"]
        and tx.lower() in canonical["transactions"],
        "Invalid Base receipt",
    )
    return dict(r)


async def source(http: httpx.AsyncClient, burn: str) -> Json:
    tx, horizon = await asyncio.gather(
        rpc(http, STELLAR, "getTransaction", {"hash": burn, "xdrFormat": "json"}),
        http.get(HORIZON + "/transactions/" + burn),
    )
    if horizon.status_code == 404:
        missing = (
            "Horizon and Stellar RPC"
            if tx and tx["status"] == "NOT_FOUND"
            else "Horizon"
        )
        raise MissingHistory(f"No record from {missing}")
    horizon.raise_for_status()
    if not tx:
        raise Pending("Stellar RPC is unavailable")
    if tx["status"] == "NOT_FOUND":
        raise MissingHistory("Stellar RPC has no record for the Horizon transaction")
    ref = horizon.json()
    require(
        tx["txHash"] == ref["hash"] == burn
        and tx["ledger"] == ref["ledger"]
        and type(ref["successful"]) is bool
        and tx["status"] == ("SUCCESS" if ref["successful"] else "FAILED"),
        "Stellar sources disagree",
    )
    if tx["status"] == "FAILED":
        raise Failed("Transaction failed on Stellar")
    return dict(tx)


async def public_source(http: httpx.AsyncClient, burn: str) -> Json:
    """Only the published example has an event preimage checked against Horizon."""
    if burn != BURN:
        return await source(http, burn)
    ref = await http.get(HORIZON + "/transactions/" + burn)
    if ref.status_code == 404:
        raise MissingHistory("The recorded dispatch is missing from Horizon")
    _, tx = recorded_events(ref.raise_for_status().json())
    return tx


def check_route(tx: Json) -> None:
    """Do not send ordinary Stellar transfers into an indefinite attestation wait."""
    meta = tx.get("resultMetaJson") or {}
    operations = (meta.get("v4") or {}).get("operations")
    if not operations or any(
        not isinstance(op.get("events"), list) for op in operations
    ):
        raise Pending("The operation details are unavailable")
    events = [event for op in operations for event in op["events"]]
    try:
        deposit = contract_event(events, MESSENGER, "deposit_for_burn")
    except ValueError as exc:
        raise Unsupported("Expected one Circle burn on Stellar Testnet") from exc
    if (
        deposit["topics"][1] != {"address": ASSET}
        or deposit["topics"][3] != {"u32": 2000}
        or fields(deposit)["destination_domain"] != {"u32": 6}
    ):
        raise Unsupported("Expected a standard USDC burn to Base Sepolia")


async def message(http: httpx.AsyncClient, burn: str) -> Json:
    iris = await http.get(IRIS, params={"transactionHash": burn})
    if iris.status_code == 404:
        raise Pending("Circle has no attestation for this burn yet")
    iris.raise_for_status()
    messages = iris.json()["messages"]
    if messages == []:
        raise Pending("Circle has no attestation for this burn yet")
    (a,) = messages
    if a["status"] != "complete":
        raise Pending("Waiting for Circle attestation")
    return dict(a)


def mint_hash(a: Json) -> str:
    mint = a.get("destinationMintTxHash") or a.get("forwardTxHash")
    if not mint:
        raise AwaitReceipt("Waiting for a matching destination mint")
    require(re.fullmatch("0x[0-9a-fA-F]{64}", mint), "Invalid Base hash")
    return str(mint)


async def destination(http: httpx.AsyncClient, tx: Json) -> Transfer:
    a = await message(http, tx["txHash"])
    return reconcile(tx, a, await base_receipt(http, mint_hash(a)))


async def verify(http: httpx.AsyncClient, burn: str) -> Transfer:
    tx = await public_source(http, burn)
    check_route(tx)
    return await destination(http, tx)


@router.get("/transfers/{burn}")
async def inspect_transfer(request: Request, burn: str) -> Transfer:
    """Check the recorded or a recent Stellar Testnet to Base Sepolia CCTP transfer, without signing."""
    if not re.fullmatch("[0-9a-fA-F]{64}", burn):
        raise HTTPException(422, "Enter a 64-digit Stellar Testnet transaction hash.")
    try:
        async with asyncio.timeout(26):
            return await verify(request.app.state.http, burn.lower())
    except Pending as exc:
        raise HTTPException(409, str(exc)) from exc
    except (httpx.HTTPError, TimeoutError) as exc:
        raise HTTPException(
            503, "One of the verification services is offline. Try again."
        ) from exc
    except (
        IndexError,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        OverflowError,
        DecodingError,
    ) as exc:
        raise HTTPException(
            409, "The sources do not confirm an exact, supported CCTP transfer."
        ) from exc
