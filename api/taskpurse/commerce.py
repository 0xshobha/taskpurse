"""The exact USDC order format used by the first-party seller and buyer."""

import base64
import hashlib
import json
import re
from uuid import UUID

from eth_account import Account
from eth_account.messages import SignableMessage, encode_defunct, encode_typed_data
from eth_utils.address import to_checksum_address
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .follow import Investigation
from .ledger import Json, require
from .pricing import BASE_USDC

CHAIN = 84532
SERVICE = "http://127.0.0.1:8133"
FACILITATOR = "https://www.x402.org/facilitator"
NETWORK = "eip155:84532"
WINDOW = 180


def pack(obj: Json) -> str:
    return base64.b64encode(json.dumps(obj, separators=(",", ":")).encode()).decode()


def unpack(value: str) -> Json:
    require(0 < len(value) <= 8192, "Invalid payment header length")
    data = json.loads(base64.b64decode(value, validate=True))
    require(isinstance(data, dict), "Invalid payment header")
    return dict(data)


class Order(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    job: UUID
    question: Investigation
    payer: str = Field(pattern="^0x[0-9a-f]{40}$")
    seller: str = Field(pattern="^0x[0-9a-f]{40}$")
    price: int = Field(strict=True, gt=0, le=10**6)

    @model_validator(mode="after")
    def nonfree(self) -> "Order":
        if self.question.follow <= 16:
            raise ValueError("Use the free follow-up")
        if (
            self.seller == self.payer
            or min(int(self.payer, 16), int(self.seller, 16)) == 0
        ):
            raise ValueError("Distinct addresses required")
        return self

    def nonce(self) -> str:
        # The signature binds this exact investigation even if the price is shared.
        raw = "|".join(
            (
                "taskpurse:v1",
                NETWORK,
                BASE_USDC.lower(),
                SERVICE,
                str(self.job),
                self.question.scope(),
                self.payer,
                self.seller,
                str(self.price),
            )
        )
        return "0x" + hashlib.sha256(raw.encode()).hexdigest()

    def resource(self) -> Json:
        return {
            "url": f"{SERVICE}/orders/{self.job}",
            "description": "TaskPurse first-party repeat withdrawal timeline, "
            + self.question.scope(),
            "mimeType": "application/json",
        }

    def terms(self) -> Json:
        return {
            "scheme": "exact",
            "network": NETWORK,
            "amount": str(self.price),
            "asset": BASE_USDC,
            "payTo": to_checksum_address(self.seller),
            "maxTimeoutSeconds": WINDOW,
            "extra": {"name": "USDC", "version": "2", "assetTransferMethod": "eip3009"},
        }

    def offer(self) -> Json:
        return {
            "x402Version": 2,
            "resource": self.resource(),
            "accepts": [self.terms()],
        }

    def authorization(self, now: int) -> Json:
        return {
            "from": to_checksum_address(self.payer),
            "to": to_checksum_address(self.seller),
            "value": str(self.price),
            "validAfter": str(now - 10),
            "validBefore": str(now + WINDOW),
            "nonce": self.nonce(),
        }

    def payload(self, auth: Json, signature: str) -> Json:
        return {
            "x402Version": 2,
            "resource": self.resource(),
            "accepted": self.terms(),
            "payload": {"authorization": auth, "signature": signature},
        }

    def verify(self, data: Json, now: int) -> int:
        pay = data["payload"]
        auth = pay["authorization"]
        signature = pay["signature"]
        require(data == self.payload(auth, signature), "Offer changed")
        expiry = int(auth["validBefore"])
        require(
            auth == self.authorization(expiry - WINDOW)
            and int(auth["validAfter"]) < now < expiry <= now + WINDOW,
            "Expired or mismatched authorization",
        )
        require(
            signer(payment_message(auth), signature) == self.payer,
            "Payment signer mismatch",
        )
        return expiry

    def challenge(self, token: str) -> str:
        return (
            f"TaskPurse order retrieval only\nOrigin {SERVICE}\nChain {NETWORK}\nOrder {self.job}\n"
            f"Buyer {self.payer}\nRequest {self.nonce()}\nChallenge {token}\nNo payment authorized."
        )


def signer(message: SignableMessage, signature: str) -> str:
    require(
        isinstance(signature, str) and re.fullmatch(r"0x[0-9a-fA-F]{130}", signature),
        "Unsupported EOA signature",
    )
    try:
        return str(Account.recover_message(message, signature=signature)).lower()
    except Exception as exc:
        raise ValueError("Invalid signature") from exc


def payment_message(auth: Json) -> SignableMessage:
    return encode_typed_data(
        domain_data={
            "name": "USDC",
            "version": "2",
            "chainId": CHAIN,
            "verifyingContract": BASE_USDC,
        },
        message_types={
            "TransferWithAuthorization": [
                {"name": k, "type": t}
                for k, t in (
                    ("from", "address"),
                    ("to", "address"),
                    ("value", "uint256"),
                    ("validAfter", "uint256"),
                    ("validBefore", "uint256"),
                    ("nonce", "bytes32"),
                )
            ]
        },
        message_data=auth,
    )


def recovery_message(order: Order, token: str) -> SignableMessage:
    return encode_defunct(text=order.challenge(token))
