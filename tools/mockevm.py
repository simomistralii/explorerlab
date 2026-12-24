"""A recorded EVM devnet node, for development and for the end-to-end tests.

This is not anvil. It answers the JSON-RPC calls the explorer makes with
deterministic data derived from a hash, so the EVM path (blocks, receipts,
fees, addresses, logs, search, fallback and quorum) can be run end to end on a
machine with no Ethereum toolchain. Every value it serves is synthetic and
``web3_clientVersion`` says so.

Two of them started with the same ``--seed`` agree on every block; give one a
different ``--seed`` and ``--fork-at`` and they agree up to that height and
split after it, which is what quorum mode is for.

    python tools/mockevm.py --port 8545
    python tools/mockevm.py --port 8548 --seed other --fork-at 3
    python tools/mockevm.py --port 8549 --chain-id 42161     # answers as Arbitrum One

The chain it serves: block 0 is empty; every later block holds one transfer
from SENDER to TOKEN that emits one Transfer log. Block 4 also holds an
expensive call whose fee (30 M gas at 500 gwei) is past 2**53 wei, so an
average that goes through a float shows up as wrong. eth_getLogs refuses a
range wider than MAX_LOG_RANGE blocks, as hosted and self-hosted nodes do.
"""

from __future__ import annotations

import argparse
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from chainlab.crypto.keccak import keccak_256

CHAIN_ID = 31337
HEIGHT = 5
BASE_TIME = 1_766_000_000
GAS_LIMIT = 30_000_000
BASE_FEE = 1_000_000_000
MAX_LOG_RANGE = 2_000

SENDER = "0xf39fd6e51aad88f6f4ce6ab8827279cfffb92266"
TOKEN = "0x5fbdb2315678afecb367f032d93f642f64180aa3"
RECIPIENT = "0x70997970c51812dc3a010c7d01b50e0d17dc79c8"
TOKEN_CODE = "0x6080604052348015600f57600080fd5b50603f80601d6000396000f3fe"
TRANSFER_TOPIC = "0x" + keccak_256(b"Transfer(address,address,uint256)").hex()
TRANSFER_SELECTOR = "0xa9059cbb"


def h32(label: str) -> str:
    return "0x" + keccak_256(label.encode()).hex()


def word(address: str) -> str:
    return "0x" + address[2:].rjust(64, "0")


class Chain:
    """The blocks, transactions and receipts one node serves."""

    def __init__(
        self, seed: str = "explorerlab", fork_at: int | None = None, height: int = HEIGHT,
        chain_id: int = CHAIN_ID,
    ) -> None:
        self.chain_id = chain_id
        self.seed = seed
        self.fork_at = fork_at
        self.height = height
        self.blocks: list[dict[str, Any]] = []
        self.transactions: dict[str, dict[str, Any]] = {}
        self.receipts: dict[str, dict[str, Any]] = {}
        parent = "0x" + "00" * 32
        for number in range(height + 1):
            block = self._block(number, parent)
            self.blocks.append(block)
            parent = block["hash"]

    def _label(self, number: int) -> str:
        # Before the fork every node uses the shared label, so they agree.
        if self.fork_at is not None and number >= self.fork_at:
            return f"{self.seed}/{number}"
        return f"explorerlab/{number}"

    def _block(self, number: int, parent: str) -> dict[str, Any]:
        label = self._label(number)
        block_hash = h32("block " + label)
        txids: list[str] = []
        gas_used = 0
        if number > 0:
            plan = [(52_000, BASE_FEE + number * 100_000_000, "transfer")]
            if number == 4:
                plan.append((GAS_LIMIT - 52_000, 500 * 10**9, "expensive"))
            for index, (gas, price, kind) in enumerate(plan):
                txid = h32(f"tx {label}/{index}")
                txids.append(txid)
                gas_used += gas
                self._transaction(number, block_hash, index, txid, gas, price, kind)
        return {
            "number": hex(number),
            "hash": block_hash,
            "parentHash": parent,
            "timestamp": hex(BASE_TIME + 12 * number),
            "gasUsed": hex(gas_used),
            "gasLimit": hex(GAS_LIMIT),
            "baseFeePerGas": hex(BASE_FEE),
            "size": hex(600 + 120 * len(txids)),
            "miner": "0x" + "00" * 20,
            "difficulty": "0x0",
            "stateRoot": h32("state " + label),
            "receiptsRoot": h32("receipts " + label),
            "logsBloom": "0x" + "00" * 256,
            "transactions": txids,
        }

    def _transaction(
        self, number: int, block_hash: str, index: int, txid: str, gas: int, price: int, kind: str
    ) -> None:
        data = TRANSFER_SELECTOR + word(RECIPIENT)[2:] + hex(10**18)[2:].rjust(64, "0")
        self.transactions[txid] = {
            "hash": txid,
            "blockNumber": hex(number),
            "blockHash": block_hash,
            "transactionIndex": hex(index),
            "from": SENDER,
            "to": TOKEN,
            "value": hex(0 if kind == "transfer" else 10**17),
            "gas": hex(gas + 10_000),
            "gasPrice": hex(price),
            "nonce": hex(2 * number + index),
            "input": data if kind == "transfer" else "0x",
            "type": "0x2",
            "chainId": hex(self.chain_id),
        }
        logs = []
        if kind == "transfer":
            logs.append(
                {
                    "address": TOKEN,
                    "topics": [TRANSFER_TOPIC, word(SENDER), word(RECIPIENT)],
                    "data": "0x" + hex(10**18)[2:].rjust(64, "0"),
                    "blockNumber": hex(number),
                    "blockHash": block_hash,
                    "transactionHash": txid,
                    "transactionIndex": hex(index),
                    "logIndex": hex(index),
                    "removed": False,
                }
            )
        self.receipts[txid] = {
            "transactionHash": txid,
            "blockNumber": hex(number),
            "blockHash": block_hash,
            "status": "0x1",
            "gasUsed": hex(gas),
            "effectiveGasPrice": hex(price),
            "contractAddress": None,
            "logs": logs,
        }

    # -- JSON-RPC -----------------------------------------------------------
    def block_by_tag(self, tag: Any) -> dict[str, Any] | None:
        if tag in {"latest", "pending", "safe", "finalized"}:
            return self.blocks[-1]
        if tag == "earliest":
            return self.blocks[0]
        number = int(str(tag), 16)
        return self.blocks[number] if 0 <= number < len(self.blocks) else None

    def _maybe_full(
        self, block: dict[str, Any] | None, params: list[Any]
    ) -> dict[str, Any] | None:
        if block is None or len(params) < 2 or not params[1]:
            return block
        return {
            **block,
            "transactions": [self.transactions[txid] for txid in block["transactions"]],
        }

    def answer(self, method: str, params: list[Any]) -> Any:
        if method == "web3_clientVersion":
            return "explorerlab-mockevm/0.1 (synthetic data, not a node)"
        if method == "eth_chainId":
            return hex(self.chain_id)
        if method == "net_version":
            return str(self.chain_id)
        if method == "eth_blockNumber":
            return hex(self.height)
        if method == "eth_gasPrice":
            return hex(BASE_FEE)
        if method == "eth_getBlockByNumber":
            return self._maybe_full(self.block_by_tag(params[0]), params)
        if method == "eth_getBlockByHash":
            wanted = str(params[0]).lower()
            block = next((b for b in self.blocks if b["hash"] == wanted), None)
            return self._maybe_full(block, params)
        if method == "eth_feeHistory":
            block = self.block_by_tag(params[1]) if len(params) > 1 else self.blocks[-1]
            if block is None:
                return None
            prices = [
                int(self.transactions[txid]["gasPrice"], 16)
                for txid in block["transactions"]
            ]
            reward = max(0, (sorted(prices)[len(prices) // 2] - BASE_FEE)) if prices else 0
            return {
                "oldestBlock": block["number"],
                "baseFeePerGas": [hex(BASE_FEE), hex(BASE_FEE)],
                "gasUsedRatio": [0.5],
                "reward": [[hex(reward)]],
            }
        if method == "eth_getTransactionByHash":
            return self.transactions.get(str(params[0]).lower())
        if method == "eth_getTransactionReceipt":
            return self.receipts.get(str(params[0]).lower())
        if method == "eth_getBalance":
            return hex(10_000 * 10**18) if str(params[0]).lower() == SENDER else "0x0"
        if method == "eth_getCode":
            return TOKEN_CODE if str(params[0]).lower() == TOKEN else "0x"
        if method == "eth_getTransactionCount":
            return hex(2 * self.height + 1) if str(params[0]).lower() == SENDER else "0x0"
        if method == "eth_call":
            return "0x"  # no ENS registry on a devnet
        if method == "eth_getLogs":
            return self.logs(params[0] if params else {})
        raise KeyError(method)

    def logs(self, query: dict[str, Any]) -> list[dict[str, Any]]:
        start = self.block_by_tag(query.get("fromBlock", "earliest"))
        end = self.block_by_tag(query.get("toBlock", "latest"))
        first = int(start["number"], 16) if start else 0
        last = int(end["number"], 16) if end else self.height
        if last - first + 1 > MAX_LOG_RANGE:
            raise RangeTooWide(f"query exceeds max block range {MAX_LOG_RANGE}")
        wanted = str(query.get("address") or "").lower()
        found = []
        for receipt in self.receipts.values():
            for log in receipt["logs"]:
                number = int(log["blockNumber"], 16)
                if first <= number <= last and (not wanted or log["address"] == wanted):
                    found.append(log)
        return sorted(found, key=lambda log: (int(log["blockNumber"], 16), int(log["logIndex"], 16)))


class RangeTooWide(Exception):
    pass


class Handler(BaseHTTPRequestHandler):
    chain: Chain

    def log_message(self, *args: Any) -> None:
        return None

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length) or b"{}")
        requests = body if isinstance(body, list) else [body]
        answers = []
        for request in requests:
            method = request.get("method", "")
            params = request.get("params") or []
            reply: dict[str, Any] = {"jsonrpc": "2.0", "id": request.get("id")}
            try:
                reply["result"] = self.chain.answer(method, params)
            except KeyError:
                reply["error"] = {"code": -32601, "message": f"method not found: {method}"}
            except RangeTooWide as exc:
                reply["error"] = {"code": -32005, "message": str(exc)}
            answers.append(reply)
        raw = json.dumps(answers if isinstance(body, list) else answers[0]).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


def _server(port: int, chain: Chain, host: str = "127.0.0.1") -> ThreadingHTTPServer:
    handler = type("BoundHandler", (Handler,), {"chain": chain})
    return ThreadingHTTPServer((host, port), handler)


def start_in_thread(
    port: int = 0, *, seed: str = "explorerlab", fork_at: int | None = None, chain_id: int = CHAIN_ID
) -> tuple[ThreadingHTTPServer, int]:
    """For the tests: a node on a free port, already serving."""
    server = _server(port, Chain(seed, fork_at, chain_id=chain_id))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, int(server.server_address[1])


def main() -> None:
    parser = argparse.ArgumentParser(description="a recorded EVM devnet node (synthetic data)")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8545)
    parser.add_argument("--seed", default="explorerlab", help="label for the blocks after --fork-at")
    parser.add_argument("--fork-at", type=int, default=None, help="first height that uses --seed")
    parser.add_argument("--chain-id", type=int, default=CHAIN_ID, help="what eth_chainId answers (31337)")
    args = parser.parse_args()
    server = _server(args.port, Chain(args.seed, args.fork_at, chain_id=args.chain_id), args.host)
    print(f"mock EVM node on http://{args.host}:{args.port} (synthetic data, chain id {args.chain_id})")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nstopping")  # Ctrl-C is how this is meant to end
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
