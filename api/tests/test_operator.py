"""Only local domains and newly created, temporary test identities."""

import os
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import pytest
from stellar_sdk import Account, Keypair
from test_seller import quote
from test_testnet import profile

from taskpurse import commerce, operator, receipts, testnet
from taskpurse.ledger import Gap
from taskpurse.trial import Trial


def local_directory():
    base = Path(__file__).resolve().parents[2] / ".local"
    base.mkdir(mode=0o700, exist_ok=True)
    return TemporaryDirectory(dir=base)


@pytest.mark.skipif(not shutil.which("stellar"), reason="Stellar CLI required")
def test_isolated_cli_signature(monkeypatch):
    with local_directory() as directory:
        env = {"PATH": os.environ["PATH"], "HOME": directory}

        def keys(cmd):
            return subprocess.run(
                [
                    "stellar",
                    "keys",
                    cmd,
                    "tp-owner",
                    "--config-dir",
                    directory,
                    "--quiet",
                ],
                capture_output=True,
                text=True,
                env=env,
                check=True,
                timeout=10,
            ).stdout.strip()

        keys("generate")
        address = keys("public-key")
        monkeypatch.setattr(
            testnet, "PASSPHRASE", "TaskPurse isolated unit test " + str(uuid4())
        )
        monkeypatch.setattr(receipts, "STELLAR", "http://127.0.0.1:1")
        tx = (
            testnet.builder(Account(address, 0))
            .append_manage_data_op("local", "only")
            .set_timeout(60)
            .build()
        )
        signed = operator.stellar_sign(Path(directory), "tp-owner", tx)
        assert signed.hash() == tx.hash() and len(signed.signatures) == 1
        Keypair.from_public_key(address).verify(
            signed.hash(), signed.signatures[0].signature
        )


@pytest.mark.parametrize("raw", [True, False])
def test_local_evm_signature_purpose(monkeypatch, raw):
    order, key, _, _ = quote(monkeypatch)
    assert commerce.CHAIN == 31337
    p = profile().model_copy(update={"buyer": order.payer})
    run = Trial(p, uuid4(), b"fixture")
    with local_directory() as directory:
        home = Path(directory)
        path = home / "buyer.key"
        with path.open("xb") as f:
            os.fchmod(f.fileno(), 0o600)
            f.write(bytes(key.key) if raw else key.key.hex().encode())
        message = commerce.recovery_message(order, "b" * 64)
        with pytest.raises(Gap):
            operator.buyer_sign(home, run, "purchase", message)
        assert (
            commerce.signer(
                message, operator.buyer_sign(home, run, "retrieve", message)
            )
            == order.payer
        )
        message = commerce.payment_message(order.authorization(100))
        assert (
            commerce.signer(
                message, operator.buyer_sign(home, run, "purchase", message)
            )
            == order.payer
        )
        with pytest.raises(Gap):
            operator.buyer_sign(home, run, "retrieve", message)
