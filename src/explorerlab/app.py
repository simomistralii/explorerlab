"""The explorer's routes.

Routing is a pure function (:meth:`ExplorerApp.handle`), so the tests exercise
every route without opening a socket: the HTTP layer is chainlab's own hardened
handler, which serves the built front end and turns this function's answer into
JSON.

Everything here is read-only except one route, ``POST /api/config?chain=…&endpoint=…``,
which edits the explorer's own config file so the endpoint list can be changed
from the page. It refuses any endpoint the chainlab policy refuses, and it
never touches a chain.
"""

from __future__ import annotations

import json
import os
import threading
import time
import urllib.parse
from collections import deque
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import chainlab
from chainlab.adapters import BitcoinAdapter, EvmAdapter, SolanaAdapter
from chainlab.adapters.base import ChainAdapter
from chainlab.chains import BITCOIN, EVM, SOLANA
from chainlab.config import Config, default_config_path
from chainlab.crypto import secp256k1
from chainlab.endpoints import FallbackClient, build_clients, quorum_call
from chainlab.errors import (
    CapabilityError,
    ChainlabError,
    ConfigError,
    PolicyError,
    RpcError,
    TransportError,
    ValidationError,
)
from chainlab.rpc import BLOCKED_HOST_PATTERNS, check_endpoint
from chainlab.tx import btc_tx
from chainlab.units import format_units

from explorerlab import __version__
from explorerlab.chains import DEFAULT_NETWORKS, load_explorer_config
from explorerlab.search import resolve
from explorerlab.views import (
    NotFound,
    address_view,
    block_markdown,
    block_view,
    hexint,
    transaction_view,
)

__all__ = ["DEFAULT_NETWORKS", "ExplorerApp"]  # DEFAULT_NETWORKS: see explorerlab.chains
ADAPTERS = {EVM: EvmAdapter, BITCOIN: BitcoinAdapter, SOLANA: SolanaAdapter}
STATUS_TTL_SECONDS = 5.0
QUORUM_HISTORY_LIMIT = 20


class ApiError(Exception):
    def __init__(self, status: int, message: str, kind: str = "error") -> None:
        self.status = status
        self.message = message
        self.kind = kind
        super().__init__(message)


def _display_url(url: str) -> str:
    """The URL as configured, minus any user:password it carries."""
    parts = urllib.parse.urlsplit(url)
    if not parts.username and not parts.password:
        return url
    netloc = parts.hostname or ""
    if parts.port:
        netloc += f":{parts.port}"
    return urllib.parse.urlunsplit((parts.scheme, netloc, parts.path, parts.query, ""))


def _query_one(query: Mapping[str, Sequence[str]], name: str, default: str | None = None) -> str:
    values = query.get(name)
    if values and values[0] != "":
        return values[0]
    if default is not None:
        return default
    raise ApiError(400, f"missing required query parameter {name!r}", "invalid")


def _query_flag(query: Mapping[str, Sequence[str]], name: str) -> bool:
    values = query.get(name) or ()
    return bool(values) and values[0].lower() in {"1", "true", "yes", "on"}


class ExplorerApp:
    def __init__(
        self,
        config: Config | None = None,
        *,
        config_path: str | Path | None = None,
        adapters: Mapping[str, ChainAdapter] | None = None,
        status_timeout: float = 4.0,
    ) -> None:
        self.config_path = Path(config_path) if config_path else default_config_path()
        self.config = config or load_explorer_config(self.config_path, must_exist=False)
        self.status_timeout = status_timeout
        self._adapters: dict[tuple[str, float], ChainAdapter] = {}
        self._injected: dict[str, ChainAdapter] = dict(adapters or {})
        self._networks = self._read_networks()
        self._lock = threading.Lock()
        self._status: dict[str, tuple[float, dict[str, Any]]] = {}
        self._quorum_history: dict[str, deque[dict[str, Any]]] = {}

    # -- resources --------------------------------------------------------
    def _read_networks(self) -> list[str]:
        """The networks the config file asks for, or every one this explorer knows."""
        try:
            payload = json.loads(self.config_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return list(DEFAULT_NETWORKS)
        declared = payload.get("networks") if isinstance(payload, dict) else None
        if not isinstance(declared, list) or not declared:
            return list(DEFAULT_NETWORKS)
        return [str(name) for name in declared]

    def networks(self) -> list[str]:
        return [key for key in self._networks if key in self.config.specs]

    def unknown_networks(self) -> list[str]:
        """Networks the config lists that it gives no chain spec for, so none are shown."""
        return [key for key in self._networks if key not in self.config.specs]

    def adapter(self, chain: str, *, timeout: float = 20.0) -> ChainAdapter:
        spec = self._spec(chain)
        if chain in self._injected:
            return self._injected[chain]
        if spec.kind not in ADAPTERS:
            raise ApiError(
                409,
                f"{chain} is a {spec.kind} node; this explorer reads Bitcoin, EVM and Solana chains",
                "not_supported",
            )
        key = (chain, timeout)
        with self._lock:
            if key not in self._adapters:
                config = self.config.chain(chain)
                clients = build_clients(config, timeout=timeout)
                client = FallbackClient(clients, chain=chain, timeout=timeout)
                self._adapters[key] = _build_adapter(spec, client)
            return self._adapters[key]

    def _spec(self, chain: str) -> Any:
        if chain not in self.config.specs:
            raise ApiError(404, f"unknown network {chain!r}", "not_found")
        return self.config.spec(chain)

    def close(self) -> None:
        for adapter in self._adapters.values():
            adapter.close()

    # -- routing ----------------------------------------------------------
    def handle(
        self, method: str, path: str, query: Mapping[str, Sequence[str]] | None = None
    ) -> tuple[int, Any]:
        query = query or {}
        parts = [urllib.parse.unquote(part) for part in path.split("/") if part]
        try:
            if method not in {"GET", "POST"}:
                raise ApiError(405, "only GET and POST are supported", "method_not_allowed")
            if method == "GET" and not parts:
                return 200, ("file", "index.html")
            if parts[:1] == ["static"]:
                if method != "GET":
                    raise ApiError(405, "static files are read with GET", "method_not_allowed")
                if len(parts) < 2:
                    raise ApiError(404, "no static file named", "not_found")
                # The build puts its assets under web/dist/static/, so the
                # "static" segment stays in the path handed to the server.
                return 200, ("file", "/".join(parts))
            if parts[:1] != ["api"]:
                raise ApiError(404, f"no route for {path}", "not_found")
            return self._api(method, parts[1:], query)
        except ApiError as exc:
            return exc.status, {"error": {"type": exc.kind, "message": exc.message}}
        except PolicyError as exc:
            return 403, {"error": {"type": "policy", "message": str(exc)}}
        except NotFound as exc:
            return 404, {"error": {"type": "not_found", "message": str(exc)}}
        except (ValidationError, ConfigError) as exc:
            return 400, {"error": {"type": "invalid", "message": str(exc)}}
        except CapabilityError as exc:
            return 409, {"error": {"type": "not_supported", "message": str(exc)}}
        except (TransportError, RpcError) as exc:
            return 503, {"error": {"type": "node", "message": str(exc)}}
        except ChainlabError as exc:
            return 500, {"error": {"type": "chainlab", "message": str(exc)}}

    def _api(
        self, method: str, parts: Sequence[str], query: Mapping[str, Sequence[str]]
    ) -> tuple[int, Any]:
        if not parts:
            raise ApiError(404, "no API route", "not_found")
        head = parts[0]
        single = len(parts) == 1
        if method == "GET" and head == "version" and single:
            return 200, self.version()
        if method == "GET" and head == "networks" and single:
            return 200, self.networks_payload()
        if method == "GET" and head == "config" and single:
            return 200, self.config_payload()
        if method == "POST" and head == "config" and single:
            return 200, self.update_endpoints(query)
        if method == "GET" and head == "search" and single:
            return 200, self.search(query)
        if method == "POST" and head in {"version", "networks", "search"}:
            raise ApiError(405, "the explorer is read-only: only GET is allowed here", "read_only")
        if head == "network" and len(parts) >= 2:
            return self._network_route(method, parts[1:], query)
        raise ApiError(404, f"no route for /api/{'/'.join(parts)}", "not_found")

    def _network_route(
        self, method: str, parts: Sequence[str], query: Mapping[str, Sequence[str]]
    ) -> tuple[int, Any]:
        if method != "GET":
            raise ApiError(405, "the explorer is read-only: only GET is allowed here", "read_only")
        chain = parts[0]
        self._spec(chain)
        if len(parts) == 1:
            return 200, self.network_payload(chain)
        action = parts[1]
        if action == "block" and len(parts) == 3:
            # Checked before the node is asked: a format this route cannot
            # answer in is bad input, not a reason to spend an RPC call.
            answer_format = (query.get("format", ["json"])[0] or "json").lower()
            if answer_format not in {"json", "markdown"}:
                raise ApiError(
                    400,
                    f"format must be json or markdown, not {answer_format!r}",
                    "invalid",
                )
            payload = block_view(self.adapter(chain), _block_id(parts[2]))
            if answer_format == "markdown":
                # The HTTP layer JSON-encodes every payload that is not a
                # file, so the Markdown travels in its own field rather than
                # as a raw text body it cannot label text/markdown.
                return 200, {
                    "view": "block",
                    "chain": chain,
                    "format": "markdown",
                    "markdown": block_markdown(payload),
                }
            return 200, payload
        if action == "tx" and len(parts) == 3:
            return 200, transaction_view(self.adapter(chain), parts[2])
        if action == "address" and len(parts) == 3:
            range_blocks = _int_param(query, "range", 1000, minimum=1, maximum=5000)
            return 200, address_view(
                self.adapter(chain),
                parts[2],
                scan_logs=_query_flag(query, "logs"),
                range_blocks=range_blocks,
            )
        if action == "quorum":
            return 200, self.quorum(chain, query)
        if action == "status":
            return 200, {"chain": chain, "status": self.status(chain)}
        raise ApiError(404, f"no route for /api/network/{'/'.join(parts)}", "not_found")

    # -- payloads ---------------------------------------------------------
    def version(self) -> dict[str, Any]:
        return {
            "name": "explorerlab",
            "version": __version__,
            "chainlab": chainlab.__version__,
            "read_only": True,
            "mode": "self-hosted only: no explorer API, no hosted indexer",
        }

    def networks_payload(self) -> dict[str, Any]:
        names = self.networks()
        statuses: dict[str, dict[str, Any]] = {}

        def probe(chain: str) -> None:
            try:
                statuses[chain] = self.status(chain)
            except Exception as exc:  # noqa: BLE001 - one chain must not sink the page
                statuses[chain] = {"state": "down", "error": f"{type(exc).__name__}: {exc}", "attempts": []}

        threads = [threading.Thread(target=probe, args=(chain,), daemon=True) for chain in names]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(self.status_timeout + 6)
        entries = []
        for chain in names:
            spec = self.config.spec(chain)
            config = self.config.chain(chain)
            entries.append(
                {
                    "chain": chain,
                    "name": spec.name,
                    "symbol": spec.symbol,
                    "kind": spec.kind,
                    "network": spec.network,
                    "endpoints": [_display_url(url) for url in config.endpoints],
                    "status": statuses.get(
                        chain, {"state": "unknown", "error": "the status probe did not finish"}
                    ),
                }
            )
        return {
            "networks": entries,
            "config_path": str(self.config_path),
            "read_only": True,
            "version": __version__,
        }

    def network_payload(self, chain: str) -> dict[str, Any]:
        spec = self.config.spec(chain)
        config = self.config.chain(chain)
        adapter = self.adapter(chain)
        return {
            "chain": chain,
            "name": spec.name,
            "symbol": spec.symbol,
            "kind": spec.kind,
            "network": spec.network,
            "decimals": spec.decimals,
            "chain_id": spec.chain_id,
            "finality_depth": spec.finality_depth,
            "notes": spec.notes,
            "endpoints": [_display_url(url) for url in config.endpoints],
            "allow_nonlocal": config.allow_nonlocal,
            "capabilities": adapter.capabilities(),
            "status": self.status(chain),
            "quorum": spec.kind == EVM and len(config.endpoints) > 1,
        }

    def status(self, chain: str) -> dict[str, Any]:
        now = time.monotonic()
        cached = self._status.get(chain)
        if cached and now - cached[0] < STATUS_TTL_SECONDS:
            return cached[1]
        result = self._probe(chain)
        self._status[chain] = (now, result)
        return result

    def _probe(self, chain: str) -> dict[str, Any]:
        started = time.monotonic()
        adapter: ChainAdapter | None = None
        try:
            # Building the client is where a bad endpoint or an unreadable
            # cookie file surfaces, so it belongs inside the try as much as the
            # call itself: a status probe must answer, not raise.
            adapter = self.adapter(chain, timeout=self.status_timeout)
            raw = adapter.status()
        except (ChainlabError, OSError) as exc:
            provenance = adapter.provenance() if adapter is not None else {
                "endpoint": None,
                "endpoints": [],
                "attempts": [],
            }
            return {
                "state": "down",
                "error": str(exc),
                "latency_ms": int((time.monotonic() - started) * 1000),
                "endpoint": provenance.get("endpoint"),
                "endpoints": [_display_url(url) for url in provenance.get("endpoints", [])],
                # A fallback is an answer from an endpoint further down the
                # list. When nothing answered, nothing fell back.
                "fallback": False,
                "attempts": _display_attempts(provenance.get("attempts", [])),
            }
        provenance = adapter.provenance()
        payload: dict[str, Any] = {
            "state": "ok",
            "latency_ms": int((time.monotonic() - started) * 1000),
            "endpoint": provenance.get("endpoint"),
            "endpoints": [_display_url(url) for url in provenance.get("endpoints", [])],
            "fallback": any(not item["ok"] for item in provenance.get("attempts", [])),
            "attempts": _display_attempts(provenance.get("attempts", [])),
            "height": raw.get("height"),
        }
        for field in (
            "network",
            "chain_id",
            "expected_chain_id",
            "chain_id_matches",
            "slot",
            "headers",
            "version",
        ):
            if field in raw:
                payload[field] = raw[field]
        return payload

    def search(self, query: Mapping[str, Sequence[str]]) -> dict[str, Any]:
        chain = _query_one(query, "chain")
        text = _query_one(query, "q")
        self._spec(chain)
        resolution = resolve(self.adapter(chain), text)
        return {
            "query": text,
            "chain": chain,
            **resolution.as_dict(),
            "view": resolution.kind,
        }

    def quorum(self, chain: str, query: Mapping[str, Sequence[str]]) -> dict[str, Any]:
        spec = self._spec(chain)
        if spec.kind != EVM:
            raise CapabilityError(
                f"quorum mode compares EVM JSON-RPC answers between nodes; {chain} is a {spec.kind} node"
            )
        config = self.config.chain(chain)
        if len(config.endpoints) < 2:
            raise CapabilityError(
                f"quorum mode needs at least two endpoints for {chain}: add a second node in the "
                "RPC configuration and it will compare them"
            )
        call = _query_one(query, "call", "blockNumber")
        value = query.get("value", [""])[0]
        method, params = _quorum_call(call, value)
        clients = build_clients(config, timeout=10.0)
        try:
            result = quorum_call(chain, method, params, clients=clients)
        finally:
            for client in clients:
                client.close()
        payload = result.as_dict()
        payload["view"] = "quorum"
        payload["call"] = call
        payload["value"] = value
        payload["summaries"] = [
            {
                "endpoint": answer.endpoint,
                "ok": answer.ok,
                "digest": answer.digest,
                "error": answer.error,
                "summary": _summarise(call, answer.value, spec),
            }
            for answer in result.answers
        ]
        payload["history"] = self._record_quorum(chain, call, value, payload)
        return payload

    def _record_quorum(
        self, chain: str, call: str, value: str, payload: Mapping[str, Any]
    ) -> list[dict[str, Any]]:
        """Keep the last comparisons for a chain, newest first.

        In memory only: a restart forgets them, which the panel says plainly.
        ``disagreed`` names the endpoints outside the largest answer group;
        when groups tie for largest there is no majority to disagree with, so
        every endpoint that answered is named.
        """
        groups: Mapping[str, Sequence[str]] = payload.get("groups") or {}
        disagreed: list[str] = []
        if payload.get("agree") is False and groups:
            largest = max(len(endpoints) for endpoints in groups.values())
            leaders = [eps for eps in groups.values() if len(eps) == largest]
            if len(leaders) == 1:
                disagreed = [
                    endpoint
                    for endpoints in groups.values()
                    if endpoints is not leaders[0]
                    for endpoint in endpoints
                ]
            else:
                disagreed = [endpoint for endpoints in groups.values() for endpoint in endpoints]
        entry = {
            "at": time.time(),
            "call": call,
            "value": value,
            "agree": payload.get("agree"),
            "answered": payload.get("answered"),
            "participants": payload.get("participants"),
            "disagreed": disagreed,
            "failed": [
                summary["endpoint"]
                for summary in payload.get("summaries", [])
                if not summary.get("ok")
            ],
            "digests": {
                summary["endpoint"]: summary.get("digest")
                for summary in payload.get("summaries", [])
            },
        }
        with self._lock:
            history = self._quorum_history.setdefault(
                chain, deque(maxlen=QUORUM_HISTORY_LIMIT)
            )
            history.append(entry)
            return list(reversed(history))

    def config_payload(self) -> dict[str, Any]:
        chains = []
        for chain in self.networks():
            spec = self.config.spec(chain)
            config = self.config.chain(chain)
            chains.append(
                {
                    "chain": chain,
                    "name": spec.name,
                    "symbol": spec.symbol,
                    "kind": spec.kind,
                    "network": spec.network,
                    "endpoints": [_display_url(url) for url in config.endpoints],
                    "allow_nonlocal": config.allow_nonlocal,
                    "auth": "cookie file" if config.cookie_file else ("basic" if config.username else "none"),
                }
            )
        return {
            "config_path": str(self.config_path),
            "generated_by": self.generated_by(),
            "chains": chains,
            "policy": {
                "hosted_providers_and_explorers_refused": len(BLOCKED_HOST_PATTERNS),
                "local_only": "an endpoint that is not on this machine needs allow_nonlocal for its chain",
                "note": (
                    "Every request goes to an endpoint in this file. There is no explorer API, no "
                    "hosted indexer, no CDN and no telemetry: the page you are reading was served "
                    "by this process."
                ),
            },
            "read_only": True,
        }

    def generated_by(self) -> dict[str, Any] | None:
        """Where the config file came from, when a tool wrote it: ``uol explorer``
        writes the program's file name and SHA-256, so the explorer can say whose
        nodes it reads. Only those plain fields are shown; anything else is ignored."""
        try:
            payload = json.loads(self.config_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        origin = payload.get("generated_by") if isinstance(payload, dict) else None
        if not isinstance(origin, dict):
            return None
        shown: dict[str, Any] = {
            key: origin[key] for key in ("tool", "program", "sha256")
            if isinstance(origin.get(key), str) and len(origin[key]) <= 200
        }
        if not shown:
            return None
        shown["edited"] = origin.get("edited") is True
        return shown

    def update_endpoints(self, query: Mapping[str, Sequence[str]]) -> dict[str, Any]:
        chain = _query_one(query, "chain")
        self._spec(chain)
        urls = [url.strip() for url in query.get("endpoint", []) if url.strip()]
        if not urls:
            raise ApiError(400, "give at least one endpoint= parameter", "invalid")
        config = self.config.chain(chain)
        for url in urls:
            # The same policy that guards a request guards the file: a hosted
            # provider is refused here, before it can be written down.
            check_endpoint(url, allow_nonlocal=config.allow_nonlocal)
        payload: dict[str, Any] = {}
        if self.config_path.exists():
            try:
                payload = json.loads(self.config_path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                raise ConfigError(f"{self.config_path} is not readable JSON: {exc}") from None
        if not isinstance(payload, dict):
            raise ConfigError(f"{self.config_path}: the top level must be a JSON object")
        chains = payload.setdefault("chains", {})
        if not isinstance(chains, dict):
            raise ConfigError(f"{self.config_path}: 'chains' must be an object")
        entry = chains.setdefault(chain, {})
        if not isinstance(entry, dict):
            raise ConfigError(f"{self.config_path}: chains.{chain} must be an object")
        entry["endpoints"] = urls
        entry.pop("endpoint", None)
        origin = payload.get("generated_by")
        if isinstance(origin, dict):
            # the file no longer says only what the tool wrote; keep that visible
            origin["edited"] = True
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.config_path.with_suffix(self.config_path.suffix + ".tmp")
        temporary.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        os.replace(temporary, self.config_path)
        self.reload()
        return {"updated": chain, "endpoints": [_display_url(url) for url in urls], **self.config_payload()}

    def reload(self) -> None:
        self.config = load_explorer_config(self.config_path, must_exist=False)
        self._networks = self._read_networks()
        with self._lock:
            for adapter in self._adapters.values():
                adapter.close()
            self._adapters.clear()
            self._status.clear()
            self._quorum_history.clear()


def _build_adapter(spec: Any, client: FallbackClient) -> ChainAdapter:
    """The adapter for a spec, built the way chainlab's own from_config builds it.

    A Bitcoin-family adapter needs the spec's network and address version
    bytes, or it validates every address as a regtest Bitcoin address: a
    mainnet Bitcoin, Litecoin or Dogecoin address would be refused.
    """
    if spec.kind == BITCOIN:
        network = spec.network if spec.network in btc_tx.NETWORKS else "regtest"
        params = spec.address_params if spec.address_versions else None
        return BitcoinAdapter(spec, client, network=network, params=params)
    adapter: ChainAdapter = ADAPTERS[spec.kind](spec, client)
    return adapter


def _display_attempts(attempts: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "endpoint": _display_url(str(attempt.get("endpoint", ""))),
            "ok": bool(attempt.get("ok")),
            "ms": attempt.get("ms"),
            **({"error": attempt["error"]} if attempt.get("error") else {}),
        }
        for attempt in attempts
    ]


def _int_param(
    query: Mapping[str, Sequence[str]], name: str, default: int, *, minimum: int, maximum: int
) -> int:
    raw = query.get(name, [""])[0]
    if raw == "":
        return default
    if not (raw.isascii() and raw.isdigit()):
        raise ApiError(400, f"{name} must be a whole number, not {raw!r}", "invalid")
    value = int(raw)
    if value < minimum or value > maximum:
        raise ApiError(400, f"{name} must be between {minimum} and {maximum}", "invalid")
    return value


def _block_id(value: str) -> int | str:
    text = value.strip()
    if text in {"latest", "pending", "safe", "finalized", "earliest"}:
        return text
    if text.isascii() and text.isdigit():
        return int(text)
    body = text[2:] if text.lower().startswith("0x") else text
    if body and all(char in "0123456789abcdefABCDEF" for char in body):
        return text
    raise ApiError(400, f"{value!r} is neither a height nor a block hash", "invalid")


def _quorum_call(call: str, value: str) -> tuple[str, list[Any]]:
    """The JSON-RPC method and parameters for one quorum comparison."""
    if call == "blockNumber":
        return "eth_blockNumber", []
    if call == "block":
        if not value:
            raise ApiError(400, "call=block needs a value: a height or a block hash", "invalid")
        if value.isascii() and value.isdigit():
            return "eth_getBlockByNumber", [hex(int(value)), False]
        if _is_hash(value):
            return "eth_getBlockByHash", [value, False]
        raise ApiError(400, f"{value!r} is not a height or a 0x block hash of 64 hex digits", "invalid")
    if call in {"balance", "code"}:
        if not value:
            raise ApiError(400, f"call={call} needs a value: an address", "invalid")
        # Checked here, once, so every node is asked the same well-formed question.
        address = secp256k1.validate_address(value)
        return ("eth_getBalance" if call == "balance" else "eth_getCode"), [address, "latest"]
    if call == "tx":
        if not value:
            raise ApiError(400, "call=tx needs a value: a transaction hash", "invalid")
        if not _is_hash(value):
            raise ApiError(400, f"{value!r} is not a 0x transaction hash of 64 hex digits", "invalid")
        return "eth_getTransactionByHash", [value]
    raise ApiError(
        400, f"unknown quorum call {call!r}; use blockNumber, block, balance, code or tx", "invalid"
    )


def _is_hash(value: str) -> bool:
    body = value[2:] if value[:2].lower() == "0x" else ""
    return len(body) == 64 and all(char in "0123456789abcdefABCDEF" for char in body)


def _summarise(call: str, value: Any, spec: Any) -> Any:
    if not call or value is None:
        return None
    if call == "blockNumber":
        return hexint(value)
    if call == "block":
        if not isinstance(value, dict):
            return None
        return {
            "number": hexint(value.get("number")),
            "hash": value.get("hash"),
            "tx_count": len(value.get("transactions") or []),
            "gas_used": hexint(value.get("gasUsed")),
        }
    if call == "balance":
        number = hexint(value)
        return {
            "amount": str(number) if number is not None else None,
            "formatted": format_units(number or 0, spec.decimals),
            "symbol": spec.symbol,
        }
    if call == "code":
        text = str(value)
        size = max(0, (len(text) - 2) // 2) if text.startswith("0x") else 0
        return {"is_contract": size > 0, "code_size": size}
    if call == "tx":
        if not isinstance(value, dict):
            return None
        return {
            "hash": value.get("hash"),
            "block": hexint(value.get("blockNumber")),
            "from": value.get("from"),
            "to": value.get("to"),
        }
    return None
