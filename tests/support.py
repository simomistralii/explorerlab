"""Helpers for the tests: a replaying node, and adapters built on one.

The explorer's routes and views are pure functions of what a node answers, so
most tests here give them recorded answers instead of a node. The few tests
that need a socket (fallback, quorum) start a real HTTP server on 127.0.0.1,
which is the same path a user's request takes.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from chainlab.adapters import BitcoinAdapter, EvmAdapter, SolanaAdapter
from chainlab.chains import CHAIN_SPECS
from chainlab.config import ChainConfig
from chainlab.endpoints import FallbackClient
from chainlab.errors import RpcError


class StubEndpoint:
    def __init__(self, label: str = "127.0.0.1:8545") -> None:
        self.label = label


class RecordedClient:
    """A client that answers from a dict keyed by method and parameters."""

    def __init__(self, calls: list[dict[str, Any]], label: str = "127.0.0.1:8545") -> None:
        self.endpoint = StubEndpoint(label)
        self.recorded: dict[str, Any] = {}
        self.errors: dict[str, dict[str, Any]] = {}
        self.unmatched: list[tuple[str, list[Any]]] = []
        for entry in calls:
            key = self._key(entry["method"], entry.get("params", []))
            if "error" in entry:
                # A recorded refusal: the node answered, with a JSON-RPC error.
                self.errors[key] = entry["error"]
            else:
                self.recorded[key] = entry["result"]

    @staticmethod
    def _key(method: str, params: Any) -> str:
        return method + "|" + json.dumps(list(params), sort_keys=True, default=str)

    def call(self, method: str, *params: Any) -> Any:
        key = self._key(method, list(params))
        if key in self.errors:
            error = self.errors[key]
            raise RpcError(method, error.get("code"), str(error.get("message", "error")))
        if key not in self.recorded:
            self.unmatched.append((method, list(params)))
            raise RpcError(method, -32601, f"no recorded answer for {method} {params}")
        return self.recorded[key]

    def batch(self, calls: Any) -> list[Any]:
        return [self.call(method, *params) for method, params in calls]

    def close(self) -> None:
        return None


def adapter_for(chain: str, calls: list[dict[str, Any]], label: str = "127.0.0.1:8545") -> Any:
    """A real chainlab adapter over recorded answers."""
    spec = CHAIN_SPECS[chain]
    client = FallbackClient([RecordedClient(calls, label=label)], chain=chain)
    if spec.kind == "evm":
        return EvmAdapter(spec, client)
    if spec.kind == "bitcoin":
        return BitcoinAdapter(spec, client)
    if spec.kind == "solana":
        return SolanaAdapter(spec, client)
    raise AssertionError(f"no adapter for {chain}")


class FakeNode:
    """A JSON-RPC node on 127.0.0.1 that answers from recorded calls.

    Unknown methods get a JSON-RPC "method not found", as a node would send,
    and ``requests`` records everything that arrived.
    """

    def __init__(self, calls: list[dict[str, Any]], *, answer: Any = None) -> None:
        replay = RecordedClient(calls)
        self.recorded = replay.recorded
        self.errors = replay.errors
        self.answer = answer
        self.requests: list[dict[str, Any]] = []
        node = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                return None

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length) or b"{}")
                node.requests.append(body)
                if node.answer is not None:
                    raw = json.dumps({"jsonrpc": "2.0", "id": body.get("id"), "result": node.answer}).encode()
                else:
                    raw = json.dumps(node._answer(body)).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self._thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self._thread.start()

    def _answer(self, request: dict[str, Any]) -> dict[str, Any]:
        key = RecordedClient._key(request.get("method", ""), request.get("params") or [])
        if key in self.errors:
            return {"jsonrpc": "2.0", "id": request.get("id"), "error": self.errors[key]}
        if key in self.recorded:
            return {"jsonrpc": "2.0", "id": request.get("id"), "result": self.recorded[key]}
        return {
            "jsonrpc": "2.0",
            "id": request.get("id"),
            "error": {"code": -32601, "message": f"not recorded: {request.get('method')}"},
        }

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def __enter__(self) -> FakeNode:
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()


def chain_config(key: str, *endpoints: str, **kwargs: Any) -> ChainConfig:
    return ChainConfig(key=key, endpoints=tuple(endpoints), **kwargs)
