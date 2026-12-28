"""The routes: read-only, policy-checked, and answering without a node where they can."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from explorerlab.app import ExplorerApp
from tests.support import FakeNode, adapter_for

EVM_BLOCK = {
    "number": "0x3",
    "hash": "0x94c7df479165822d1ab5e9845d914231a6e264ebd596b950b515c3d3567a2264",
    "parentHash": "0x0b317a",
    "timestamp": "0x6946a4b0",
    "transactions": [],
    "size": "0x2db",
    "gasUsed": "0xd4be",
    "gasLimit": "0x1c9c380",
    "baseFeePerGas": "0x2da4d15b1",
}


class StatusStub:
    """An adapter that only has to answer status(), for the networks route."""

    kind = "evm"

    def __init__(self, chain: str, height: int, *, fallback: bool = False) -> None:
        self.chain = chain
        self.height = height
        self.fallback = fallback

    def status(self) -> dict[str, Any]:
        return {"chain": self.chain, "height": self.height, "endpoint": "127.0.0.1:8545", "network": "devnet"}

    def provenance(self) -> dict[str, Any]:
        attempts = [{"endpoint": "127.0.0.1:1", "ok": not self.fallback, "ms": 1, "error": "refused"}]
        return {
            "chain": self.chain,
            "endpoint": "127.0.0.1:8545",
            "endpoints": ["127.0.0.1:1", "127.0.0.1:8545"],
            "attempts": attempts,
        }

    def capabilities(self) -> dict[str, str]:
        return {"blocks": "stub"}

    def close(self) -> None:
        return None


POLYGON_SPEC = {
    "key": "polygon",
    "kind": "evm",
    "name": "Polygon",
    "symbol": "POL",
    "network": "mainnet",
    "default_endpoint": "http://127.0.0.1:8547",
    "decimals": 18,
    "chain_id": 137,
    "finality_depth": 128,
}


def _config(tmp_path: Path, chains: dict[str, Any]) -> Path:
    path = tmp_path / "explorerlab.json"
    specs = [POLYGON_SPEC] if "polygon" in chains else []
    payload = {"networks": list(chains), "chains": chains, "chain_specs": specs}
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_version_says_what_this_is() -> None:
    app = ExplorerApp(config_path="/tmp/does-not-exist-explorerlab.json")
    status, payload = app.handle("GET", "/api/version")
    assert status == 200
    assert payload["read_only"] is True
    assert "no explorer API" in payload["mode"]


def test_the_index_and_the_static_files_come_from_the_same_process() -> None:
    app = ExplorerApp(config_path="/tmp/does-not-exist-explorerlab.json")
    assert app.handle("GET", "/") == (200, ("file", "index.html"))
    assert app.handle("GET", "/static/index-abc.js") == (200, ("file", "static/index-abc.js"))


def test_networks_reports_a_state_per_chain_and_whether_it_fell_back(tmp_path: Path) -> None:
    path = _config(
        tmp_path,
        {"ethereum": {"endpoint": "http://127.0.0.1:8545"}, "polygon": {"endpoint": "http://127.0.0.1:8547"}},
    )
    app = ExplorerApp(
        config_path=path,
        adapters={
            "ethereum": StatusStub("ethereum", 5),
            "polygon": StatusStub("polygon", 9, fallback=True),
        },
    )
    status, payload = app.handle("GET", "/api/networks")
    assert status == 200
    by_chain = {entry["chain"]: entry for entry in payload["networks"]}
    assert by_chain["ethereum"]["status"]["state"] == "ok"
    assert by_chain["ethereum"]["status"]["height"] == 5
    assert by_chain["polygon"]["status"]["fallback"] is True


def test_a_chain_that_does_not_answer_is_reported_not_hidden(tmp_path: Path) -> None:
    class Broken(StatusStub):
        def status(self) -> dict[str, Any]:
            from chainlab.errors import TransportError

            raise TransportError("cannot reach 127.0.0.1:8545: connection refused")

    path = _config(tmp_path, {"ethereum": {"endpoint": "http://127.0.0.1:8545"}})
    app = ExplorerApp(config_path=path, adapters={"ethereum": Broken("ethereum", 0)})
    _, payload = app.handle("GET", "/api/networks")
    status = payload["networks"][0]["status"]
    assert status["state"] == "down"
    assert "connection refused" in status["error"]


def test_an_unknown_network_is_a_404() -> None:
    app = ExplorerApp(config_path="/tmp/does-not-exist-explorerlab.json")
    status, payload = app.handle("GET", "/api/network/dogechain/block/1")
    assert status == 404
    assert payload["error"]["type"] == "not_found"


def test_the_explorer_refuses_to_post_to_a_chain_route(tmp_path: Path) -> None:
    path = _config(tmp_path, {"ethereum": {"endpoint": "http://127.0.0.1:8545"}})
    app = ExplorerApp(config_path=path, adapters={"ethereum": StatusStub("ethereum", 5)})
    status, payload = app.handle("POST", "/api/network/ethereum/block/1")
    assert status == 405
    assert "read-only" in payload["error"]["message"]


def test_a_block_route_returns_the_view_and_its_source(tmp_path: Path) -> None:
    path = _config(tmp_path, {"ethereum": {"endpoint": "http://127.0.0.1:8545"}})
    adapter = adapter_for(
        "ethereum",
        [{"method": "eth_getBlockByNumber", "params": ["0x3", False], "result": EVM_BLOCK}],
    )
    app = ExplorerApp(config_path=path, adapters={"ethereum": adapter})
    status, payload = app.handle("GET", "/api/network/ethereum/block/3")
    assert status == 200
    assert payload["block"]["height"] == 3
    assert payload["source"]["endpoint"] == "127.0.0.1:8545"


def test_a_block_route_can_answer_in_markdown(tmp_path: Path) -> None:
    path = _config(tmp_path, {"ethereum": {"endpoint": "http://127.0.0.1:8545"}})
    adapter = adapter_for(
        "ethereum",
        [{"method": "eth_getBlockByNumber", "params": ["0x3", False], "result": EVM_BLOCK}],
    )
    app = ExplorerApp(config_path=path, adapters={"ethereum": adapter})
    status, payload = app.handle(
        "GET", "/api/network/ethereum/block/3", {"format": ["markdown"]}
    )
    assert status == 200
    assert payload["format"] == "markdown"
    markdown = payload["markdown"]
    assert markdown.startswith("# ethereum block 3")
    assert "| height | 3 |" in markdown
    assert EVM_BLOCK["hash"] in markdown
    assert EVM_BLOCK["parentHash"] in markdown
    assert "| transactions | 0 |" in markdown


def test_an_unknown_block_format_is_a_400_before_any_node_is_asked(tmp_path: Path) -> None:
    path = _config(tmp_path, {"ethereum": {"endpoint": "http://127.0.0.1:8545"}})
    app = ExplorerApp(config_path=path, adapters={"ethereum": StatusStub("ethereum", 5)})
    status, payload = app.handle(
        "GET", "/api/network/ethereum/block/3", {"format": ["yaml"]}
    )
    assert status == 400
    assert "format" in payload["error"]["message"]


def test_a_bad_block_identifier_is_a_400(tmp_path: Path) -> None:
    path = _config(tmp_path, {"ethereum": {"endpoint": "http://127.0.0.1:8545"}})
    app = ExplorerApp(config_path=path, adapters={"ethereum": StatusStub("ethereum", 5)})
    status, payload = app.handle("GET", "/api/network/ethereum/block/not-a-hash")
    assert status == 400


def test_the_config_route_lists_endpoints_and_the_rule(tmp_path: Path) -> None:
    path = _config(tmp_path, {"ethereum": {"endpoints": ["http://127.0.0.1:8545", "http://127.0.0.1:8548"]}})
    app = ExplorerApp(config_path=path, adapters={"ethereum": StatusStub("ethereum", 5)})
    status, payload = app.handle("GET", "/api/config")
    assert status == 200
    assert payload["chains"][0]["endpoints"] == ["http://127.0.0.1:8545", "http://127.0.0.1:8548"]
    assert payload["policy"]["hosted_providers_and_explorers_refused"] > 20


def test_endpoints_can_be_replaced_from_the_page_and_the_file_changes(tmp_path: Path) -> None:
    path = _config(tmp_path, {"ethereum": {"endpoint": "http://127.0.0.1:8545"}})
    app = ExplorerApp(config_path=path, adapters={"ethereum": StatusStub("ethereum", 5)})
    status, payload = app.handle(
        "POST",
        "/api/config",
        {"chain": ["ethereum"], "endpoint": ["http://127.0.0.1:8545", "http://127.0.0.1:8555"]},
    )
    assert status == 200
    assert payload["endpoints"] == ["http://127.0.0.1:8545", "http://127.0.0.1:8555"]
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["chains"]["ethereum"]["endpoints"] == ["http://127.0.0.1:8545", "http://127.0.0.1:8555"]
    assert "endpoint" not in saved["chains"]["ethereum"]


def test_a_hosted_provider_is_refused_and_nothing_is_written(tmp_path: Path) -> None:
    path = _config(tmp_path, {"ethereum": {"endpoint": "http://127.0.0.1:8545"}})
    before = path.read_text(encoding="utf-8")
    app = ExplorerApp(config_path=path, adapters={"ethereum": StatusStub("ethereum", 5)})
    status, payload = app.handle(
        "POST", "/api/config", {"chain": ["ethereum"], "endpoint": ["https://mainnet.infura.io/v3/key"]}
    )
    assert status == 403
    assert payload["error"]["type"] == "policy"
    assert path.read_text(encoding="utf-8") == before


def test_another_machine_needs_allow_nonlocal(tmp_path: Path) -> None:
    path = _config(tmp_path, {"ethereum": {"endpoint": "http://127.0.0.1:8545"}})
    app = ExplorerApp(config_path=path, adapters={"ethereum": StatusStub("ethereum", 5)})
    status, payload = app.handle(
        "POST", "/api/config", {"chain": ["ethereum"], "endpoint": ["http://10.0.0.5:8545"]}
    )
    assert status == 403
    assert "allow_nonlocal" in payload["error"]["message"]


def test_quorum_agrees_and_disagrees_between_two_real_sockets(tmp_path: Path) -> None:
    calls = [{"method": "eth_blockNumber", "params": [], "result": "0x5"}]
    with FakeNode(calls) as first, FakeNode(calls) as second:
        path = _config(
            tmp_path, {"ethereum": {"endpoints": [first.url, second.url]}}
        )
        app = ExplorerApp(config_path=path)
        status, payload = app.handle("GET", "/api/network/ethereum/quorum", {"call": ["blockNumber"]})
        assert status == 200
        assert payload["agree"] is True
        assert payload["answered"] == 2

    with FakeNode(calls) as first, FakeNode(calls, answer="0x6") as second:
        path = _config(tmp_path, {"ethereum": {"endpoints": [first.url, second.url]}})
        app = ExplorerApp(config_path=path)
        status, payload = app.handle("GET", "/api/network/ethereum/quorum", {"call": ["blockNumber"]})
        assert status == 200
        assert payload["agree"] is False
        assert len(payload["groups"]) == 2
        assert payload["summaries"][1]["summary"] == 6


def test_quorum_history_keeps_the_last_comparisons_and_names_who_disagreed(
    tmp_path: Path,
) -> None:
    calls = [{"method": "eth_blockNumber", "params": [], "result": "0x5"}]
    with FakeNode(calls) as first, FakeNode(calls, answer="0x6") as second:
        path = _config(tmp_path, {"ethereum": {"endpoints": [first.url, second.url]}})
        app = ExplorerApp(config_path=path)
        _, payload = app.handle(
            "GET", "/api/network/ethereum/quorum", {"call": ["blockNumber"]}
        )
        assert len(payload["history"]) == 1
        entry = payload["history"][0]
        assert entry["agree"] is False
        # One against one: no majority, so both endpoints are named.
        assert sorted(entry["disagreed"]) == sorted(
            summary["endpoint"] for summary in payload["summaries"]
        )
        assert entry["failed"] == []
        assert set(entry["digests"]) == {s["endpoint"] for s in payload["summaries"]}

        for _ in range(25):
            _, payload = app.handle(
                "GET", "/api/network/ethereum/quorum", {"call": ["blockNumber"]}
            )
        # Bounded: only the last 20 comparisons are kept, newest first.
        assert len(payload["history"]) == 20
        assert payload["history"][0]["at"] >= payload["history"][-1]["at"]


def test_quorum_needs_two_endpoints(tmp_path: Path) -> None:
    path = _config(tmp_path, {"ethereum": {"endpoint": "http://127.0.0.1:8545"}})
    app = ExplorerApp(config_path=path, adapters={"ethereum": StatusStub("ethereum", 5)})
    status, payload = app.handle("GET", "/api/network/ethereum/quorum", {"call": ["blockNumber"]})
    assert status == 409
    assert "at least two endpoints" in payload["error"]["message"]


def test_quorum_is_an_evm_feature(tmp_path: Path) -> None:
    path = _config(tmp_path, {"bitcoin": {"endpoints": ["http://127.0.0.1:18443", "http://127.0.0.1:18444"]}})
    app = ExplorerApp(config_path=path, adapters={"bitcoin": StatusStub("bitcoin", 5)})
    status, payload = app.handle("GET", "/api/network/bitcoin/quorum", {"call": ["blockNumber"]})
    assert status == 409
    assert "EVM" in payload["error"]["message"]


def test_search_route_resolves_and_names_the_view(tmp_path: Path) -> None:
    path = _config(tmp_path, {"ethereum": {"endpoint": "http://127.0.0.1:8545"}})
    app = ExplorerApp(config_path=path, adapters={"ethereum": StatusStub("ethereum", 5)})
    status, payload = app.handle(
        "GET", "/api/search", {"chain": ["ethereum"], "q": ["0x70997970C51812dc3A010C7d01b50e0d17dc79C8"]}
    )
    assert status == 200
    assert payload["kind"] == "address"
    assert payload["view"] == "address"


def test_a_request_without_its_parameter_is_a_400(tmp_path: Path) -> None:
    path = _config(tmp_path, {"ethereum": {"endpoint": "http://127.0.0.1:8545"}})
    app = ExplorerApp(config_path=path, adapters={"ethereum": StatusStub("ethereum", 5)})
    status, payload = app.handle("GET", "/api/search", {"chain": ["ethereum"]})
    assert status == 400
    assert "q" in payload["error"]["message"]


def test_no_route_is_a_404_with_json(tmp_path: Path) -> None:
    app = ExplorerApp(config_path=tmp_path / "nothing.json")
    status, payload = app.handle("GET", "/api/nope")
    assert status == 404
    assert "error" in payload


@pytest.mark.parametrize("method", ["PUT", "DELETE"])
def test_other_methods_are_refused(method: str, tmp_path: Path) -> None:
    app = ExplorerApp(config_path=tmp_path / "nothing.json")
    status, _ = app.handle(method, "/api/version")
    assert status == 405
