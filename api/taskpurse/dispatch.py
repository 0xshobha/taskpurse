"""Public event proof for the one recorded Nightshift dispatch."""

import hashlib
import json
from pathlib import Path
from uuid import UUID

from stellar_sdk import StrKey, xdr

from .ledger import Json, require

BURN = "d4edaed00f7b72fe576e5f3f6ded637c2def17e625289d8dd2ca8611c8bc5326"


JOB = UUID("d475a6db-8a1a-5fca-84c0-15360932ef7e")


def job_key(job: UUID) -> bytes:
    return hashlib.sha256(b"taskpurse:job:v1" + job.bytes).digest()


def committed_events(source: Json, events: list[Json]) -> tuple[str, Json]:
    """Rebuild Stellar's success preimage. No raw transaction metadata is needed."""
    result = xdr.TransactionResult.from_xdr(source["result_xdr"])
    if (
        result.result.code != xdr.TransactionResultCode.txSUCCESS
        or not result.result.results
    ):
        raise ValueError("Missing successful Stellar result")
    (operation,) = result.result.results
    invoke = operation.tr.invoke_host_function_result if operation.tr else None
    if not invoke or not invoke.success:
        raise ValueError("No contract invocation result")
    preimage = xdr.InvokeHostFunctionSuccessPreImage.from_json_dict(
        {"return_value": "void", "events": events}
    )
    digest = hashlib.sha256(preimage.to_xdr_bytes()).digest()
    require(
        digest == invoke.success.hash
        and source["hash"] == BURN
        and source["successful"] is True,
        "Dispatch events do not match the Stellar result",
    )
    verified = preimage.to_json_dict()["events"]
    # XDR JSON uses a raw 32-byte hash. The RPC contract-event reader
    # expects the same bytes encoded as a Stellar contract address.
    for event in verified:
        event["contract_id"] = StrKey.encode_contract(
            bytes.fromhex(event["contract_id"])
        )
    return digest.hex(), {
        "txHash": BURN,
        "ledger": source["ledger"],
        "status": "SUCCESS",
        "resultMetaJson": {"v4": {"operations": [{"events": verified}]}},
    }


def recorded_events(source: Json) -> tuple[str, Json]:
    events = json.loads(Path(__file__).with_name("dispatch-events.json").read_text())
    return committed_events(source, events)
