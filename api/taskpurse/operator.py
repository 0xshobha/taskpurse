"""Inspect a private test run or perform one explicitly selected step."""

import argparse
import asyncio
import json
import os
import stat
import subprocess
import sys
from pathlib import Path
from uuid import UUID

import httpx
from eth_account import Account
from eth_account.messages import SignableMessage
from eth_account.signers.local import LocalAccount
from stellar_sdk import TransactionEnvelope

from . import receipts, testnet
from .ledger import Gap, require
from .trial import STEPS, Trial


def private_path(path: Path) -> None:
    info = path.lstat()
    require(
        not path.is_symlink()
        and info.st_uid == os.getuid()
        and not (info.st_mode & 0o077)
        and (stat.S_ISDIR(info.st_mode) or stat.S_ISREG(info.st_mode)),
        "Use a private, owner-only test directory and files",
    )


def stellar_sign(
    directory: Path, role: str, tx: TransactionEnvelope
) -> TransactionEnvelope:
    private_path(directory)
    require(
        role in ("tp-owner", "tp-agent")
        and tx.network_passphrase == testnet.PASSPHRASE
        and not tx.signatures,
        "Unexpected signing request",
    )
    flags = ["--config-dir", str(directory), "--quiet"]
    env = {"PATH": os.environ["PATH"], "HOME": str(directory)}
    address = subprocess.run(
        ["stellar", "keys", "public-key", role, *flags],
        capture_output=True,
        text=True,
        timeout=10,
        check=True,
        env=env,
    ).stdout.strip()
    require(address == tx.transaction.source.account_id, "Wrong local Stellar identity")
    result = subprocess.run(
        [
            "stellar",
            "tx",
            "sign",
            *flags,
            "--no-cache",
            "--network-passphrase",
            testnet.PASSPHRASE,
            "--rpc-url",
            receipts.STELLAR,
            "--sign-with-key",
            role,
        ],
        input=tx.to_xdr(),
        text=True,
        capture_output=True,
        timeout=30,
        check=True,
        env=env,
    )
    return TransactionEnvelope.from_xdr(result.stdout.strip(), testnet.PASSPHRASE)


def buyer_account(directory: Path, trial: Trial) -> LocalAccount:
    """Validate the disposable signer locally before reserving a payment intent."""
    private_path(directory)
    path = directory / "buyer.key"
    private_path(path)
    require(path.stat().st_size <= 68, "Unexpected signer format")
    data = path.read_bytes()
    try:
        key: LocalAccount = Account.from_key(
            data if len(data) == 32 else data.decode("ascii").strip()
        )
    except Exception:
        raise Gap("Invalid test buyer format") from None
    require(key.address.lower() == trial.profile.buyer, "Wrong test buyer")
    return key


def buyer_sign(
    directory: Path, trial: Trial, action: str, message: SignableMessage
) -> str:
    require(
        (action == "purchase" and message.version == b"\x01")
        or (action == "retrieve" and message.version == b"E"),
        "Wrong signature purpose",
    )
    key = buyer_account(directory, trial)
    return "0x" + bytes(key.sign_message(message).signature).hex()


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "directory",
        type=Path,
        help="Private trial directory. Defaults to local status only.",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--observe",
        action="store_true",
        help="Check the outstanding transaction without signing",
    )
    mode.add_argument(
        "--permit",
        choices=(*STEPS, "resume-unsent", "purchase", "retrieve"),
        help="Sign and send this one operation, or sign an order lookup for retrieve",
    )
    parser.add_argument(
        "--binding",
        help="Required for signatures. Match the reviewed profile, run and Wasm.",
    )
    args = parser.parse_args()
    home = args.directory.absolute()
    profile = testnet.Profile.model_validate_json((home / "plan.json").read_text())
    trial = Trial(
        profile, UUID((home / "run").read_text().strip()), testnet.WASM.read_bytes()
    )
    if args.permit:
        require(
            args.binding == trial.binding,
            "Review the run binding before authorizing a step",
        )
    if args.permit or args.observe:
        async with httpx.AsyncClient(timeout=20, trust_env=False) as http:
            if args.observe:
                await trial.advance(http, "observe")
            elif args.permit in STEPS:
                await trial.submit(
                    http, args.permit, lambda role, tx: stellar_sign(home, role, tx)
                )
            elif args.permit == "resume-unsent":
                buyer_account(home, trial)
                await trial.resume_unsent(http)
            else:
                buyer_account(home, trial)
                await trial.advance(
                    http,
                    args.permit,
                    lambda msg: buyer_sign(home, trial, args.permit, msg),
                )
    print(
        json.dumps(
            {
                **trial.status(),
                "binding": trial.binding,
                "profile": profile.model_dump(by_alias=True),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except receipts.Pending:
        sys.exit(
            "Pending. Check status and wait before the next observation. No new payment."
        )
    except Gap as exc:
        sys.exit(str(exc))
    except Exception as exc:
        # Avoid printing credentials, simulated envelopes or provider response bodies.
        sys.exit(
            f"{type(exc).__name__}. Stop and inspect local status before taking another action."
        )
