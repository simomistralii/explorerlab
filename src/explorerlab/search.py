"""Search: one box, four kinds of answer.

A query is classified by its shape first (a height, a hash, an address, a
name), then resolved against the node, because only the node can say whether a
64-character hash is a block or a transaction. When the node cannot answer, the
error says which call was tried, not just "not found".

ENS is resolved through the registry contract with eth_call, so it works on a
node that has the ENS deployment and reports honestly when it does not.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from chainlab.adapters.base import ChainAdapter
from chainlab.crypto import base58, bech32
from chainlab.crypto.keccak import keccak_256
from chainlab.errors import RpcError, TransportError, ValidationError

from explorerlab.views import Source, node_answered_with_error

ENS_REGISTRY = "0x00000000000C2E074eC69A0dFb2997BA6C7d2e1e"
# keccak256("resolver(bytes32)")[:4] and keccak256("addr(bytes32)")[:4]
SELECTOR_RESOLVER = "0x0178b8bf"
SELECTOR_ADDR = "0x3b3b57de"

HEX = re.compile(r"^[0-9a-fA-F]+$")


@dataclass(frozen=True)
class Resolution:
    kind: str  # block | transaction | address
    value: str
    note: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "value": self.value, "note": self.note}


def namehash(name: str) -> str:
    """EIP-137 namehash, computed here rather than trusted from anywhere."""
    node = b"\x00" * 32
    if name in {"", "."}:
        return "0x" + node.hex()
    labels = name.lower().rstrip(".").split(".")
    for label in reversed(labels):
        node = keccak_256(node + keccak_256(label.encode("utf-8")))
    return "0x" + node.hex()


def _address_from_word(word: str) -> str | None:
    if not word or word in {"0x", "0x0"}:
        return None
    body = word[2:] if word.startswith("0x") else word
    if len(body) < 40:
        return None
    address = "0x" + body[-40:]
    return None if int(address, 16) == 0 else address


def resolve_ens(adapter: ChainAdapter, source: Source, name: str) -> str:
    """The address a name points at, through the registry contract on this node."""
    node = namehash(name)
    registry_code = source.call("eth_getCode", ENS_REGISTRY, "latest")
    if not registry_code or registry_code in {"0x", "0x0"}:
        raise ValidationError(
            f"this node has no ENS registry at {ENS_REGISTRY}, so {name!r} cannot be resolved here. "
            "ENS resolution is an eth_call against the registry, so it needs a node on a chain "
            "where ENS is deployed."
        )
    resolver_word = source.call(
        "eth_call", {"to": ENS_REGISTRY, "data": SELECTOR_RESOLVER + node[2:]}, "latest"
    )
    resolver = _address_from_word(str(resolver_word or ""))
    if resolver is None:
        raise ValidationError(f"{name!r} has no resolver in the ENS registry on {adapter.chain}")
    answer = source.call(
        "eth_call", {"to": resolver, "data": SELECTOR_ADDR + node[2:]}, "latest"
    )
    address = _address_from_word(str(answer or ""))
    if address is None:
        raise ValidationError(f"{name!r} has a resolver but no address recorded on {adapter.chain}")
    return address


def _is_hex(text: str) -> bool:
    return bool(HEX.match(text))


def _try(call: Any, *args: Any) -> bool:
    """True when the call returns something, False when the node says no.

    Only an answer counts as "no": a null, or a JSON-RPC error from every
    endpoint. A node that cannot be reached is not a node saying no, so that
    is raised, rather than reported as "neither a block nor a transaction".
    """
    try:
        value = call(*args)
    except ValidationError:
        return False
    except (RpcError, TransportError) as exc:
        if node_answered_with_error(exc):
            return False
        raise
    return value is not None


def resolve(adapter: ChainAdapter, query: str) -> Resolution:
    text = query.strip()
    if not text:
        raise ValidationError("nothing to search for")
    if adapter.kind == "evm":
        return _resolve_evm(adapter, text)
    if adapter.kind == "bitcoin":
        return _resolve_bitcoin(adapter, text)
    if adapter.kind == "solana":
        return _resolve_solana(adapter, text)
    raise ValidationError(f"{adapter.chain}: search is not supported for a {adapter.kind} node")


def _resolve_evm(adapter: ChainAdapter, text: str) -> Resolution:
    if "." in text and not text.startswith("0x"):
        source = Source(adapter)
        address = resolve_ens(adapter, source, text)
        return Resolution("address", address, f"resolved from {text} with eth_call on the ENS registry")
    if text.isascii() and text.isdigit():
        return Resolution("block", text)
    if text.lower().startswith("0x"):
        body = text[2:]
        if not _is_hex(body):
            raise ValidationError(f"{text!r} is not hexadecimal")
        if len(body) == 40:
            return Resolution("address", "0x" + body)
        if len(body) == 64:
            block = _try(adapter.client.call, "eth_getBlockByHash", text, False)
            if block:
                return Resolution("block", text)
            transaction = _try(adapter.client.call, "eth_getTransactionByHash", text)
            if transaction:
                return Resolution("transaction", text)
            raise ValidationError(
                f"{text} is neither a block nor a transaction on {adapter.chain}: "
                "the node answered null to eth_getBlockByHash and eth_getTransactionByHash"
            )
        raise ValidationError(
            f"{text!r} is {len(body)} hex characters: an address is 40, a block or transaction hash is 64"
        )
    raise ValidationError(
        f"{text!r} is not a height, a 0x hash, an address, or a name this node can resolve"
    )


def _resolve_bitcoin(adapter: ChainAdapter, text: str) -> Resolution:
    if text.isascii() and text.isdigit():
        return Resolution("block", text)
    body = text[2:] if text.lower().startswith("0x") else text
    if len(body) == 64 and _is_hex(body):
        txid = body.lower()
        transaction = _try(adapter.client.call, "getrawtransaction", txid, True)
        if transaction:
            return Resolution("transaction", txid)
        block = _try(adapter.client.call, "getblock", body)
        if block:
            return Resolution("block", body)
        raise ValidationError(
            f"{text} is neither a transaction nor a block this node knows. A transaction also "
            "needs txindex=1 on the node to be readable by id."
        )
    # An address: bech32 (bc1/bcrt1/tb1) or base58check. The address view
    # validates it properly; here the shape is enough to route.
    lowered = text.lower()
    if lowered.startswith(("bc1", "tb1", "bcrt1", "ltc1")):
        try:
            bech32.decode_segwit(text)
        except Exception as exc:  # noqa: BLE001 - any failure means "not an address"
            raise ValidationError(f"{text!r} is not a valid bech32 address: {exc}") from None
        return Resolution("address", text)
    try:
        payload = base58.decode_check(text)
    except Exception:  # noqa: BLE001 - any failure means "not an address"
        payload = b""
    if len(payload) == 21:
        return Resolution("address", text)
    raise ValidationError(
        f"{text!r} is not a block height, a transaction id, a block hash, or a Bitcoin address"
    )


def _resolve_solana(adapter: ChainAdapter, text: str) -> Resolution:
    if text.isascii() and text.isdigit():
        return Resolution("block", text)
    try:
        raw = base58.decode(text)
    except Exception:  # noqa: BLE001 - any failure means "not base58"
        raise ValidationError(f"{text!r} is not a slot, a base58 address, or a signature") from None
    if len(raw) == 64:
        return Resolution("transaction", text)
    if len(raw) == 32:
        return Resolution("address", text)
    raise ValidationError(
        f"{text!r} decodes to {len(raw)} bytes: a Solana address is 32 and a signature is 64"
    )
