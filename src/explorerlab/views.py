"""The explorer's views.

One function per chain kind for blocks, transactions and addresses. Everything
here is a pure function of an adapter's answers: no caching, no writes, no
second data source. The provenance of every answer is collected as the view is
built, so the page can say which endpoint answered and which ones were tried
first.

The one rule that shapes the address view: a node that keeps no address index
cannot list an address's history, and this module says so instead of showing an
empty list that looks like "no transactions".
"""

from __future__ import annotations

import base64
import binascii
import re
from datetime import datetime, timezone
from typing import Any

from chainlab.adapters.base import ChainAdapter
from chainlab.adapters.bitcoin import BitcoinAdapter
from chainlab.crypto import secp256k1
from chainlab.crypto.keccak import keccak_256
from chainlab.endpoints import AllEndpointsFailed
from chainlab.errors import CapabilityError, RpcError, TransportError, ValidationError
from chainlab.units import format_units


class NotFound(ValidationError):
    """The node answered, and what was asked for is not on its chain.

    A subclass of chainlab's ValidationError so every caller that handled "bad
    input" still handles it; the routes turn it into a 404 instead of a 400.
    """


#: Bitcoin Core's RPC codes for "no such block" (-5, RPC_INVALID_ADDRESS_OR_KEY,
#: which getblock uses for an unknown hash) and "height out of range" (-8).
BITCOIN_NOT_FOUND_CODES = {-5, -8}
#: JSON-RPC 2.0's "method not found".
METHOD_NOT_FOUND = -32601
#: How far back from the tip to look for a slot that has a block: a leader can
#: skip its slot, and then getBlock answers null for it.
SOLANA_SKIPPED_SLOT_LOOKBACK = 32
#: The second fee source reads every transaction in the block, so it stops at
#: a size a page should not pull down just to cross-check an average.
FEE_SECOND_SOURCE_MAX_TXS = 1000


_RPC_CODE = re.compile(r"\(code (-?\d+)\)\s*$")


def rpc_codes(exc: BaseException) -> set[int] | None:
    """The JSON-RPC error codes the node(s) answered with, or None.

    chainlab's FallbackClient tries every endpoint and, when none succeeds,
    raises AllEndpointsFailed, a TransportError, even when each node did
    answer, just with a JSON-RPC error. A view needs to tell "the node said no
    such block" from "the node is down", so this reads the code each endpoint
    answered with. None means at least one endpoint never answered at all.
    """
    if isinstance(exc, RpcError):
        return {exc.code} if exc.code is not None else None
    if isinstance(exc, AllEndpointsFailed):
        codes: set[int] = set()
        for attempt in exc.attempts:
            match = _RPC_CODE.search(attempt.error or "")
            if match is None:
                return None
            codes.add(int(match.group(1)))
        return codes or None
    return None


def node_answered_with_error(exc: BaseException) -> bool:
    """True when every endpoint answered, and answered with a JSON-RPC error."""
    return rpc_codes(exc) is not None


def hexint(value: Any, default: int | None = None) -> int | None:
    """An integer from a JSON-RPC hex string (or an int, or a decimal string)."""
    if value is None:
        return default
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    text = str(value)
    try:
        return int(text, 16) if text.startswith("0x") else int(text)
    except ValueError:
        return default


class Source:
    """Collects where a view's answers came from, across every call it makes."""

    def __init__(self, adapter: ChainAdapter) -> None:
        self.adapter = adapter
        self.attempts: list[dict[str, Any]] = []
        self.used: list[str] = []
        self.fallback = False
        self.calls = 0

    def note(self) -> None:
        self.calls += 1
        provenance = self.adapter.provenance()
        for attempt in provenance["attempts"]:
            self.attempts.append(attempt)
            if not attempt["ok"]:
                self.fallback = True
        endpoint = provenance.get("endpoint")
        if endpoint and (not self.used or self.used[-1] != endpoint):
            self.used.append(endpoint)

    def call(self, method: str, *params: Any) -> Any:
        value = self.adapter.client.call(method, *params)
        self.note()
        return value

    def batch(self, calls: list[tuple[str, list[Any]]]) -> list[Any]:
        values = self.adapter.client.batch(calls)
        self.note()
        return values

    def as_dict(self) -> dict[str, Any]:
        return {
            "chain": self.adapter.chain,
            "endpoint": self.used[-1] if self.used else self.adapter.endpoint,
            "endpoints_used": self.used,
            "fallback": self.fallback,
            "calls": self.calls,
            "attempts": self.attempts,
        }


def amount(spec: Any, value: int | None) -> dict[str, Any] | None:
    if value is None:
        return None
    return {
        "amount": str(value),
        "formatted": format_units(int(value), spec.decimals),
        "symbol": spec.symbol,
    }


def _fee_summary(fees: list[int]) -> dict[str, Any]:
    # Integer arithmetic: a fee in wei passes 2**53 at about 0.009 ETH, past
    # which a float mean is no longer the exact average of the receipts.
    average = sum(fees) // len(fees) if fees else None
    return {
        "samples": len(fees),
        "average": str(average) if average is not None else None,
        "average_gwei": _gwei(average),
        "min": str(min(fees)) if fees else None,
        "max": str(max(fees)) if fees else None,
    }


def _gwei(wei: int | None) -> str | None:
    """Wei in gwei, because 96162021975574 wei is a number nobody reads."""
    if wei is None:
        return None
    return f"{wei / 1_000_000_000:,.3f}".replace(",", " ")


def _input_sender(inputs: list[dict[str, Any]]) -> str | None:
    """The sender of a Bitcoin transaction, when its inputs name one address."""
    spendable = [item for item in inputs if not item.get("coinbase")]
    if not spendable:
        return "coinbase (a mining reward)"
    addresses = [item["address"] for item in spendable if item.get("address")]
    if len(spendable) == 1 and addresses:
        return str(addresses[0])
    if addresses:
        return f"{len(spendable)} inputs from {len(set(addresses))} addresses"
    return None


# -- blocks ---------------------------------------------------------------
def block_view(adapter: ChainAdapter, identifier: int | str) -> dict[str, Any]:
    source = Source(adapter)
    if adapter.kind == "evm":
        block = _evm_block(adapter, source, identifier)
    elif adapter.kind == "bitcoin":
        block = _bitcoin_block(adapter, source, identifier)
    elif adapter.kind == "solana":
        block = _solana_block(adapter, source, identifier)
    else:
        raise ValidationError(f"{adapter.chain}: no block view for a {adapter.kind} node")
    return {"view": "block", "chain": adapter.chain, "block": block, "source": source.as_dict()}


def _evm_block(adapter: ChainAdapter, source: Source, identifier: int | str) -> dict[str, Any]:
    if isinstance(identifier, int):
        payload = source.call("eth_getBlockByNumber", hex(identifier), False)
    elif identifier in {"latest", "pending", "safe", "finalized", "earliest"}:
        payload = source.call("eth_getBlockByNumber", identifier, False)
    else:
        payload = source.call("eth_getBlockByHash", identifier, False)
    if payload is None:
        raise NotFound(f"block {identifier!r} not found on {adapter.chain}")

    txids = list(payload.get("transactions") or [])
    gas_used = hexint(payload.get("gasUsed"))
    gas_limit = hexint(payload.get("gasLimit"))
    fees: list[int] = []
    # The average fee is not a field a node keeps: it is gas used times the
    # price each transaction paid, which lives in the receipts. Sample the
    # first transactions of the block rather than fetching all of them, and
    # say how many were sampled.
    sample = txids[:20]
    if sample:
        try:
            receipts = source.batch([("eth_getTransactionReceipt", [txid]) for txid in sample])
        except (RpcError, Exception):  # noqa: BLE001 - a fee average is not worth failing a block
            receipts = []
        for receipt in receipts:
            if not isinstance(receipt, dict):
                continue
            used = hexint(receipt.get("gasUsed"))
            price = hexint(receipt.get("effectiveGasPrice"))
            if price is None:
                price = hexint(receipt.get("gasPrice"))
            if used is not None and price is not None:
                fees.append(used * price)

    return {
        "height": hexint(payload.get("number")),
        "hash": payload.get("hash"),
        "parent_hash": payload.get("parentHash"),
        "timestamp": hexint(payload.get("timestamp")),
        "tx_count": len(txids),
        "txids": txids[:100],
        "size": hexint(payload.get("size")),
        "gas": {
            "used": gas_used,
            "limit": gas_limit,
            "base_fee": hexint(payload.get("baseFeePerGas")),
            "base_fee_gwei": _gwei(hexint(payload.get("baseFeePerGas"))),
            # An empty block used 0% of its gas: that is an answer, not a gap.
            "utilization": round(gas_used / gas_limit, 4) if gas_used is not None and gas_limit else None,
        },
        "fee": _fee_with_second_source(
            source, payload, fees, sampled=len(sample), total=len(txids), gas_used=gas_used
        ),
        "miner": payload.get("miner"),
        "difficulty": hexint(payload.get("difficulty")),
        "extra": {
            "state_root": payload.get("stateRoot"),
            "receipts_root": payload.get("receiptsRoot"),
            "logs_bloom_bytes": 256 if payload.get("logsBloom") else 0,
        },
    }


def _fee_with_second_source(
    source: Source,
    payload: dict[str, Any],
    fees: list[int],
    *,
    sampled: int,
    total: int,
    gas_used: int | None,
) -> dict[str, Any]:
    """The receipt-sample average, cross-checked a second way.

    The second number prices every transaction in the block from the full
    transaction objects (a legacy ``gasPrice``, or a type-2 cap resolved
    against the base fee ``eth_feeHistory`` reports for the block) and
    multiplies the mean price by the block's mean gas per transaction. It
    needs no receipts, but it is an estimate: it assumes every transaction
    used the average gas. When the two disagree by more than 1% both are
    shown and neither is picked; ``comparison`` says which is which.
    """
    fee = {**_fee_summary(fees), "note": _fee_note(len(fees), sampled, total)}
    second, why_not = _second_fee_average(source, payload, total=total, gas_used=gas_used)
    fee["second"] = second
    first = int(fee["average"]) if fee["average"] is not None else None
    if second is None:
        fee["agree"] = None
        fee["comparison"] = (
            f"only one fee average is shown: {why_not}, so there is no second "
            "number to compare it with"
        )
        return fee
    other = int(second["average"])
    if first is None:
        fee["agree"] = None
        fee["comparison"] = (
            "the receipt sample produced no average; the number shown is the "
            "second source alone (full transactions plus eth_feeHistory), an estimate"
        )
        return fee
    fee["agree"] = abs(first - other) * 100 <= max(first, other)
    fee["comparison"] = (
        "the two fee averages agree within 1%: the first is the receipt sample "
        "above, the second prices every transaction in the block from the full "
        "transactions plus eth_feeHistory"
        if fee["agree"]
        else "the two fee averages disagree by more than 1% and neither is picked: "
        "the first is the receipt sample above (what those transactions paid), "
        "the second prices every transaction in the block from the full "
        "transactions plus eth_feeHistory (an estimate: it assumes every "
        "transaction used the block's average gas)"
    )
    return fee


def _second_fee_average(
    source: Source, payload: dict[str, Any], *, total: int, gas_used: int | None
) -> tuple[dict[str, Any] | None, str]:
    if total == 0:
        return None, "the block has no transactions"
    if total > FEE_SECOND_SOURCE_MAX_TXS:
        return None, (
            f"the block has {total} transactions, more than the "
            f"{FEE_SECOND_SOURCE_MAX_TXS} the second source will read in full"
        )
    height = hexint(payload.get("number"))
    if height is None or gas_used is None:
        return None, "the block has no height or gas total yet (a pending block)"
    try:
        history = source.call("eth_feeHistory", hex(1), hex(height), [50])
        full = source.call("eth_getBlockByNumber", hex(height), True)
    except Exception:  # noqa: BLE001 - a cross-check is not worth failing a block
        return None, "the node did not answer eth_feeHistory or the full block"
    base_fee = None
    reward = None
    if isinstance(history, dict):
        base_fees = history.get("baseFeePerGas") or []
        base_fee = hexint(base_fees[0]) if base_fees else None
        rewards = history.get("reward") or []
        if rewards and isinstance(rewards[0], list) and rewards[0]:
            reward = hexint(rewards[0][0])
    if base_fee is None:
        base_fee = hexint(payload.get("baseFeePerGas"))
    transactions = (full or {}).get("transactions") if isinstance(full, dict) else None
    if not isinstance(transactions, list) or not transactions:
        return None, "the node returned no full transactions for the block"
    prices: list[int] = []
    for transaction in transactions:
        if not isinstance(transaction, dict):
            continue
        cap = hexint(transaction.get("maxFeePerGas"))
        if cap is not None:
            priority = hexint(transaction.get("maxPriorityFeePerGas")) or 0
            prices.append(min(cap, (base_fee or 0) + priority))
            continue
        price = hexint(transaction.get("gasPrice"))
        if price is not None:
            prices.append(price)
    if not prices:
        return None, "no transaction in the block carries a gas price or a fee cap"
    average = sum(prices) * gas_used // (len(prices) * total)
    return {
        "samples": len(prices),
        "average": str(average),
        "average_gwei": _gwei(average),
        "base_fee": str(base_fee) if base_fee is not None else None,
        "median_priority_fee": str(reward) if reward is not None else None,
        "note": (
            f"every transaction priced from the full block ({len(prices)} of {total}) "
            "with the base fee from eth_feeHistory, at the block's average gas"
        ),
    }, ""

def _fee_note(averaged: int, sampled: int, total: int) -> str:
    """Say exactly what the fee average is an average of."""
    if total == 0:
        return "no transactions in this block, so there is no fee to average"
    if averaged == 0:
        return "the node answered none of the transaction receipts, so no fee average is shown"
    if averaged == total:
        return "average over every transaction receipt in the block"
    return f"average over {averaged} of the block's {total} transaction receipts, not the whole block"


def _bitcoin_block(adapter: ChainAdapter, source: Source, identifier: int | str) -> dict[str, Any]:
    try:
        if isinstance(identifier, int):
            block_hash = source.call("getblockhash", identifier)
        elif identifier == "latest":
            block_hash = source.call("getbestblockhash")
        elif identifier in {"pending", "safe", "finalized", "earliest"}:
            raise ValidationError(
                f"{identifier!r} is an EVM block tag; a Bitcoin block is a height, a hash or latest"
            )
        else:
            block_hash = identifier
        payload = source.call("getblock", block_hash, 1)
    except (RpcError, TransportError) as exc:
        codes = rpc_codes(exc)
        if codes and codes <= BITCOIN_NOT_FOUND_CODES:
            raise NotFound(f"block {identifier!r} not found on {adapter.chain}") from None
        raise
    if not payload:
        raise NotFound(f"block {identifier!r} not found on {adapter.chain}")
    height = int(payload["height"])
    txids = list(payload.get("tx") or [])
    fee: dict[str, Any] = {"samples": 0, "average": None, "min": None, "max": None, "note": ""}
    try:
        # By hash, not height: a hash can name a block that lost a reorg, and
        # the stats for its height would then be another block's.
        stats = source.call("getblockstats", payload.get("hash") or height)
    except (RpcError, Exception):  # noqa: BLE001 - stats need undo data; a block view does not
        stats = None
    if isinstance(stats, dict):
        fee = {
            # avgfee, minfee and maxfee leave the coinbase out, so it is not a sample.
            "samples": max(0, int(stats.get("txs", len(txids))) - 1),
            "average": str(int(stats.get("avgfee", 0))),
            "min": str(int(stats.get("minfee", 0))),
            "max": str(int(stats.get("maxfee", 0))),
            "note": "from getblockstats, which needs the node's undo data",
        }
    else:
        fee["note"] = "this node did not answer getblockstats, so no fee average is shown"
    return {
        "height": height,
        "hash": payload.get("hash"),
        "parent_hash": payload.get("previousblockhash"),
        "timestamp": payload.get("time"),
        "tx_count": len(txids),
        "txids": txids[:100],
        "size": payload.get("size"),
        "extra": {
            "weight": payload.get("weight"),
            "difficulty": payload.get("difficulty"),
            "merkle_root": payload.get("merkleroot"),
            "version": payload.get("version"),
            "nonce": payload.get("nonce"),
            "bits": payload.get("bits"),
            "chainwork": payload.get("chainwork"),
        },
        "fee": fee,
    }


def _solana_block(adapter: ChainAdapter, source: Source, identifier: int | str) -> dict[str, Any]:
    options = {
        "encoding": "jsonParsed",
        "transactionDetails": "signatures",
        "rewards": False,
        "maxSupportedTransactionVersion": 0,
    }
    if identifier == "latest":
        # The newest slot with a block: the tip itself may have been skipped by
        # its leader, so step back until a slot answers.
        tip = int(source.call("getSlot") or 0)
        for slot in range(tip, max(-1, tip - SOLANA_SKIPPED_SLOT_LOOKBACK), -1):
            payload = source.call("getBlock", slot, options)
            if payload is not None:
                break
        else:
            raise NotFound(
                f"no block in the {SOLANA_SKIPPED_SLOT_LOOKBACK} slots up to {tip} on {adapter.chain}"
            )
    else:
        if isinstance(identifier, str):
            if not identifier.isascii() or not identifier.isdigit():
                raise ValidationError(
                    f"{identifier!r} is not a slot number; a Solana block is identified by slot"
                )
            identifier = int(identifier)
        slot = identifier
        payload = source.call("getBlock", slot, options)
        if payload is None:
            raise NotFound(
                f"slot {slot} has no block on {adapter.chain} (skipped, pruned or not yet produced)"
            )
    signatures = list(payload.get("signatures") or [])
    return {
        "height": slot,
        "hash": payload.get("blockhash"),
        "parent_hash": payload.get("previousBlockhash"),
        "timestamp": payload.get("blockTime"),
        "tx_count": len(signatures),
        "txids": signatures[:100],
        "size": None,
        "extra": {
            "parent_slot": payload.get("parentSlot"),
            "rewards_present": bool(payload.get("rewards")),
            "block_height": payload.get("blockHeight"),
        },
        "fee": {"samples": 0, "average": None, "min": None, "max": None,
                "note": "a Solana node reports the fee per transaction, not a per-block average"},
    }


def _markdown_cell(value: Any) -> str:
    """One table cell: a missing value is a dash, and a pipe cannot break the row."""
    if value is None:
        return "—"
    return str(value).replace("\r", " ").replace("\n", " ").replace("|", "\\|")


def block_markdown(payload: dict[str, Any]) -> str:
    """A block view as Markdown, with the fields the block page shows.

    For pasting into a review or an issue, where the JSON payload is noise and
    a screenshot cannot be searched. The source endpoint stays in, because a
    pasted block that does not say which node answered is only half a citation.
    """
    block = payload.get("block") or {}
    chain = payload.get("chain") or "unknown"
    height = block.get("height")
    title = f"# {chain} block {height}" if height is not None else f"# {chain} block"
    timestamp = block.get("timestamp")
    when = (
        datetime.fromtimestamp(timestamp, tz=timezone.utc).isoformat().replace("+00:00", "Z")
        if isinstance(timestamp, (int, float)) and not isinstance(timestamp, bool)
        else None
    )
    rows: list[tuple[str, Any]] = [
        ("height", height),
        ("hash", block.get("hash")),
        ("parent", block.get("parent_hash")),
        ("time", when),
        ("transactions", block.get("tx_count")),
        ("size", block.get("size")),
    ]
    gas = block.get("gas")
    if isinstance(gas, dict):
        utilization = gas.get("utilization")
        rows += [
            ("gas used", gas.get("used")),
            ("gas limit", gas.get("limit")),
            (
                "utilisation",
                f"{utilization * 100:.1f}%" if isinstance(utilization, (int, float)) else None,
            ),
            (
                "base fee",
                f"{gas['base_fee_gwei']} gwei" if gas.get("base_fee_gwei") else gas.get("base_fee"),
            ),
        ]
    fee = block.get("fee")
    if isinstance(fee, dict):
        rows += [
            (
                "average fee",
                f"{fee['average_gwei']} gwei" if fee.get("average_gwei") else fee.get("average"),
            ),
            ("fee samples", fee.get("note")),
        ]
    extra = block.get("extra")
    if isinstance(extra, dict):
        rows += [
            (key.replace("_", " "), value)
            for key, value in extra.items()
            if value is not None
        ]
    source = payload.get("source")
    if isinstance(source, dict) and source.get("endpoint"):
        rows.append(("source", source["endpoint"]))

    lines = [title, "", "| field | value |", "| --- | --- |"]
    lines += [f"| {_markdown_cell(label)} | {_markdown_cell(value)} |" for label, value in rows]
    txids = list(block.get("txids") or [])
    tx_count = block.get("tx_count")
    lines += ["", f"## Transactions ({tx_count if tx_count is not None else len(txids)})", ""]
    if txids:
        lines += [f"{index}. `{txid}`" for index, txid in enumerate(txids)]
        if isinstance(tx_count, int) and tx_count > len(txids):
            lines += ["", f"_first {len(txids)} of {tx_count} shown_"]
    else:
        lines.append("No transactions in this block.")
    return "\n".join(lines) + "\n"


# -- transactions ---------------------------------------------------------
def transaction_view(adapter: ChainAdapter, txid: str) -> dict[str, Any]:
    source = Source(adapter)
    try:
        transaction = adapter.get_transaction(txid)
    except NotFound:
        raise
    except ValidationError as exc:
        # chainlab says "transaction … not found on <chain>" when the node
        # answered null; that is a 404, anything else is still bad input.
        if " not found on " in str(exc):
            raise NotFound(str(exc)) from None
        raise
    source.note()
    if adapter.kind == "evm":
        details = _evm_transaction_details(adapter, source, txid, transaction.raw)
    elif adapter.kind == "bitcoin":
        details = _bitcoin_transaction_details(adapter, source, txid, transaction.raw)
    elif adapter.kind == "solana":
        details = _solana_transaction_details(transaction.raw)
    else:
        raise ValidationError(f"{adapter.chain}: no transaction view for a {adapter.kind} node")
    fee = details.pop("fee_amount", None)
    sender = transaction.from_address
    if sender is None and details.get("kind") == "bitcoin":
        sender = _input_sender(list(details.get("inputs") or []))
    return {
        "view": "transaction",
        "chain": adapter.chain,
        "transaction": {
            "txid": transaction.txid,
            "block_height": transaction.block_height,
            "block_time": transaction.block_time,
            "from": sender,
            "to": transaction.to_address,
            "value": amount(adapter.spec, transaction.value),
            "fee": amount(adapter.spec, fee if fee is not None else transaction.fee),
            "status": transaction.status,
            "details": details,
        },
        "source": source.as_dict(),
    }


def _evm_transaction_details(
    adapter: ChainAdapter, source: Source, txid: str, raw: Any
) -> dict[str, Any]:
    receipt = None
    try:
        receipt = source.call("eth_getTransactionReceipt", txid)
    except (RpcError, Exception):  # noqa: BLE001 - a pending transaction has no receipt yet
        receipt = None
    gas_used = hexint((receipt or {}).get("gasUsed"))
    effective = hexint((receipt or {}).get("effectiveGasPrice"))
    if effective is None:  # a price of 0 is a price (a devnet, a zero-fee chain)
        effective = hexint((raw or {}).get("gasPrice"))
    fee_amount = gas_used * effective if gas_used is not None and effective is not None else None
    data = str((raw or {}).get("input") or "0x")
    logs = []
    for item in (receipt or {}).get("logs") or []:
        logs.append(
            {
                "index": hexint(item.get("logIndex")),
                "address": item.get("address"),
                "topics": item.get("topics") or [],
                "data": item.get("data"),
            }
        )
    return {
        "kind": "evm",
        "nonce": hexint((raw or {}).get("nonce")),
        "gas_limit": hexint((raw or {}).get("gas")),
        "gas_used": gas_used,
        "gas_price": effective,
        "status_from_receipt": (
            "success" if hexint((receipt or {}).get("status")) == 1
            else "failed" if receipt else "pending"
        ),
        "contract_address": (receipt or {}).get("contractAddress"),
        "input": {
            "selector": data[:10] if len(data) >= 10 else None,
            "bytes": max(0, (len(data) - 2) // 2) if data.startswith("0x") else 0,
            "data": data if len(data) <= 2 + 2 * 512 else data[: 2 + 2 * 512] + "…",
        },
        "logs": logs,
        "logs_note": "logs come from the transaction receipt on this node",
        "fee_amount": fee_amount,
    }


def _bitcoin_transaction_details(
    adapter: ChainAdapter, source: Source, txid: str, raw: Any
) -> dict[str, Any]:
    # Verbosity 1, which the adapter asks for, carries no input values; the fee
    # needs them, so ask again at verbosity 2 and keep verbosity 1 as the
    # fallback when a node refuses (an old Core, or txindex off).
    payload = raw or {}
    try:
        detailed = source.call("getrawtransaction", txid, 2)
    except Exception:  # noqa: BLE001 - a missing detail must not hide the transaction
        detailed = None
    if isinstance(detailed, dict):
        payload = detailed
    inputs: list[dict[str, Any]] = []
    total_in = 0
    every_input_known = True
    for vin in payload.get("vin") or []:
        if vin.get("coinbase"):
            inputs.append({"coinbase": True, "value": None, "address": None, "txid": None, "vout": None})
            every_input_known = False
            continue
        prevout = vin.get("prevout") or {}
        script = prevout.get("scriptPubKey") or {}
        value = prevout.get("value")
        satoshis = int(round(float(value) * 100_000_000)) if value is not None else None
        if satoshis is None:
            every_input_known = False
        else:
            total_in += satoshis
        inputs.append(
            {
                "txid": vin.get("txid"),
                "vout": vin.get("vout"),
                "address": script.get("address"),
                "type": script.get("type"),
                "value": satoshis,
                "sequence": vin.get("sequence"),
            }
        )
    outputs: list[dict[str, Any]] = []
    total_out = 0
    for index, vout in enumerate(payload.get("vout") or []):
        script = vout.get("scriptPubKey") or {}
        satoshis = int(round(float(vout.get("value", 0)) * 100_000_000))
        total_out += satoshis
        outputs.append(
            {
                "n": vout.get("n", index),
                "address": script.get("address"),
                "type": script.get("type"),
                "value": satoshis,
                "script_hex": script.get("hex"),
                "spent": None,
            }
        )
    fee_amount = total_in - total_out if every_input_known and total_in >= total_out else None
    return {
        "kind": "bitcoin",
        "inputs": inputs,
        "outputs": outputs,
        "total_in": total_in if every_input_known else None,
        "total_out": total_out,
        "size": payload.get("size"),
        "vsize": payload.get("vsize"),
        "weight": payload.get("weight"),
        "confirmations": payload.get("confirmations"),
        "locktime": payload.get("locktime"),
        "inputs_note": _inputs_note(inputs, every_input_known),
        "fee_amount": fee_amount,
    }


def _inputs_note(inputs: list[dict[str, Any]], every_input_known: bool) -> str:
    if every_input_known:
        return ""
    if inputs and all(item.get("coinbase") for item in inputs):
        return "a coinbase transaction spends no earlier output: it creates the block reward and fees"
    return "input values come from the node's prevout data; without txindex=1 they are missing"


def _solana_transaction_details(raw: Any) -> dict[str, Any]:
    payload = raw or {}
    message = (payload.get("transaction") or {}).get("message") or {}
    meta = payload.get("meta") or {}
    instructions = []
    for item in message.get("instructions") or []:
        parsed = item.get("parsed")
        instructions.append(
            {
                "program": item.get("program") or item.get("programId"),
                "program_id": item.get("programId"),
                "type": parsed.get("type") if isinstance(parsed, dict) else None,
                "accounts": item.get("accounts") or [],
                "data": item.get("data") if not isinstance(parsed, dict) else None,
                "parsed": parsed if isinstance(parsed, dict) else None,
                "stack_height": item.get("stackHeight"),
            }
        )
    keys = []
    for entry in message.get("accountKeys") or []:
        if isinstance(entry, dict):
            keys.append({"pubkey": entry.get("pubkey"), "signer": entry.get("signer"),
                         "writable": entry.get("writable")})
        else:
            keys.append({"pubkey": entry, "signer": None, "writable": None})
    return {
        "kind": "solana",
        "slot": payload.get("slot"),
        "instructions": instructions,
        "accounts": keys,
        "logs": (meta.get("logMessages") or [])[:60],
        "compute_units": meta.get("computeUnitsConsumed"),
        "err": meta.get("err"),
        "signers": [key["pubkey"] for key in keys if key["signer"]],
        "fee_amount": int(meta.get("fee", 0)) if meta.get("fee") is not None else None,
        "instructions_note": "instructions come from the node's jsonParsed encoding",
    }


def _solana_data_len(account: dict[str, Any]) -> int | None:
    """The account's data size in bytes, whichever encoding the node chose.

    jsonParsed gives {"program", "parsed", "space"} for a program it knows and
    falls back to ["<base64>", "base64"] for one it does not; the size of the
    parsed JSON (its number of keys) says nothing about either.
    """
    data = account.get("data")
    if isinstance(data, dict) and isinstance(data.get("space"), int):
        return int(data["space"])
    if isinstance(account.get("space"), int):
        return int(account["space"])
    if isinstance(data, list) and len(data) == 2 and data[1] == "base64" and isinstance(data[0], str):
        try:
            return len(base64.b64decode(data[0], validate=True))
        except (ValueError, binascii.Error):
            return None
    return None


# -- addresses ------------------------------------------------------------
def address_view(
    adapter: ChainAdapter, address: str, *, scan_logs: bool = False, range_blocks: int = 1000
) -> dict[str, Any]:
    source = Source(adapter)
    if adapter.kind == "evm":
        body = _evm_address(adapter, source, address, scan_logs=scan_logs, range_blocks=range_blocks)
    elif adapter.kind == "bitcoin":
        body = _bitcoin_address(adapter, source, address)
    elif adapter.kind == "solana":
        body = _solana_address(adapter, source, address)
    else:
        raise ValidationError(f"{adapter.chain}: no address view for a {adapter.kind} node")
    return {
        "view": "address",
        "chain": adapter.chain,
        "address": address,
        "account": body,
        "source": source.as_dict(),
    }


def _evm_address(
    adapter: ChainAdapter,
    source: Source,
    address: str,
    *,
    scan_logs: bool,
    range_blocks: int,
) -> dict[str, Any]:
    # One normalised address for every call in this view: the node sees the
    # checksummed form everywhere, and the page shows the same one.
    checked = secp256k1.validate_address(address)
    balance = adapter.get_balance(checked)
    source.note()
    code = source.call("eth_getCode", checked, "latest")
    nonce = source.call("eth_getTransactionCount", checked, "latest")
    is_contract = bool(code) and code not in {"0x", "0x0"}
    body: dict[str, Any] = {
        "address": checked,
        "balance": amount(adapter.spec, balance.amount),
        "nonce": hexint(nonce),
        "contract": {
            "is_contract": is_contract,
            "code_size": max(0, (len(code) - 2) // 2) if code and code.startswith("0x") else 0,
            # EIP-1052's code hash, computed here from the bytes the node returned.
            "code_hash": (
                "0x" + keccak_256(bytes.fromhex(code[2:])).hex()
                if is_contract and code.startswith("0x")
                else None
            ),
        },
        "history": {
            "state": "unavailable",
            "reason": (
                "An EVM node keeps no address index. It answers a balance and a code lookup, but "
                "there is no standard JSON-RPC call that lists an address's transactions."
            ),
            "alternative": (
                "Contract events can be read with eth_getLogs filtered by address over a bounded "
                "block range, and an archive node's trace/debug API can list native transfers if "
                "you run one. This explorer does the first, below."
            ),
        },
    }
    if scan_logs:
        tip = adapter.get_block_height()
        source.note()
        # The last `range_blocks` blocks, tip included, and to the tip that was
        # read rather than "latest", so the range shown is the range asked.
        start = max(0, tip - max(1, min(range_blocks, 5000)) + 1)
        try:
            logs = source.call(
                "eth_getLogs",
                {"address": checked, "fromBlock": hex(start), "toBlock": hex(tip)},
            )
        except (RpcError, TransportError) as exc:
            # A node may refuse a wide eth_getLogs (too many results, a range
            # cap): that is a fact about the scan, not a reason to lose the page.
            if not node_answered_with_error(exc):
                raise
            body["logs"] = {
                "state": "error",
                "reason": exc.message if isinstance(exc, RpcError) else str(exc),
                "from_block": start,
                "to_block": tip,
            }
        else:
            items = []
            for item in (logs or [])[:100]:
                items.append(
                    {
                        "block": hexint(item.get("blockNumber")),
                        "txid": item.get("transactionHash"),
                        "address": item.get("address"),
                        "topics": item.get("topics") or [],
                        "log_index": hexint(item.get("logIndex")),
                    }
                )
            body["logs"] = {
                "state": "native",
                "from_block": start,
                "to_block": tip,
                "count": len(logs or []),
                "items": items,
                "note": (
                    "events only, from eth_getLogs over the range shown; native value transfers "
                    "leave no log and are not in this list"
                ),
            }
    return body


def _bitcoin_address(adapter: ChainAdapter, source: Source, address: str) -> dict[str, Any]:
    if not isinstance(adapter, BitcoinAdapter):
        raise ValidationError(f"{adapter.chain}: the UTXO set comes from a Bitcoin node")
    try:
        balance = adapter.get_balance(address)
        source.note()
        utxos = adapter.get_utxos(address)
        source.note()
    except (RpcError, TransportError) as exc:
        # Older Bitcoin-family nodes (forks that branched before Bitcoin Core
        # 0.17) have no scantxoutset: the node says "method not found".
        if rpc_codes(exc) == {METHOD_NOT_FOUND}:
            raise CapabilityError(
                f"the {adapter.spec.name} node behind this endpoint has no scantxoutset, so it cannot "
                "list an address's unspent outputs or its balance. A node with scantxoutset (Bitcoin "
                "Core 0.17 or later, or a fork built on it) can."
            ) from None
        raise
    return {
        "balance": amount(adapter.spec, balance.amount),
        "note": balance.note,
        "utxos": [
            {
                "txid": item["txid"],
                "vout": item["vout"],
                "value": amount(adapter.spec, item["value"]),
                "height": item.get("height"),
            }
            for item in utxos[:100]
        ],
        "utxo_count": len(utxos),
        "history": {
            "state": "unavailable",
            "reason": (
                "Bitcoin Core keeps no address index. scantxoutset answers the UTXO set, which is "
                "the balance and the unspent outputs, but it cannot list what an address spent."
            ),
            "alternative": (
                "A local index (chainlab's indexer, or any indexer you run) is the only way to "
                "answer that from your own data."
            ),
        },
    }


def _solana_address(adapter: ChainAdapter, source: Source, address: str) -> dict[str, Any]:
    balance = adapter.get_balance(address)
    source.note()
    info = None
    try:
        info = source.call("getAccountInfo", address, {"encoding": "jsonParsed"})
    except (RpcError, TransportError) as exc:
        if not node_answered_with_error(exc):
            raise
        info = None
    value = (info or {}).get("value") if isinstance(info, dict) else None
    history = adapter.get_history(address, limit=25)
    source.note()
    account = value if isinstance(value, dict) else {}
    details: dict[str, Any] = {
        "owner": account.get("owner"),
        "executable": account.get("executable"),
        "lamports": account.get("lamports"),
        "data_len": _solana_data_len(account) if account else None,
        "rent_epoch": account.get("rentEpoch"),
    }
    return {
        "balance": amount(adapter.spec, balance.amount),
        "account": details,
        "history": {
            "state": "native",
            "reason": "",
            "items": [
                {
                    "txid": entry.txid,
                    "slot": entry.block_height,
                    "block_time": entry.block_time,
                    "direction": entry.direction,
                    "counterparty": entry.counterparty,
                    "amount": amount(adapter.spec, entry.amount),
                    "fee": amount(adapter.spec, entry.fee),
                }
                for entry in history
            ],
            "note": "getSignaturesForAddress on your node: a Solana node keeps this index itself",
        },
    }
