"""End to end: the installed command, run as a user runs it, against real sockets.

Nothing here imports the explorer's routes. Each test starts the
``explorerlab`` command in a fresh directory outside the checkout (so it
works the same against an installed wheel), points it at nodes listening on
127.0.0.1, and reads what a user would read: the terminal, the exit code, the
HTTP answers. The nodes are the recorded ones in ``tools/`` (an EVM devnet and
a Solana localnet, synthetic data) and a recorded Bitcoin node.

Set ``EXPLORERLAB_E2E_INSTALLED=1`` when the package under test is a built
wheel: the front end must then come from inside the package.
"""

from __future__ import annotations

import contextlib
import http.client
import importlib.util
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from chainlab.crypto import base58, bech32

from tests.support import FakeNode

ROOT = Path(__file__).resolve().parents[1]
INSTALLED = os.environ.get("EXPLORERLAB_E2E_INSTALLED") == "1"


def _tool(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"explorerlab_tools_{name}", ROOT / "tools" / f"{name}.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


mockevm = _tool("mockevm")
mocknode = _tool("mocknode")

BTC_TIP = "00" * 31 + "66"
BTC_UNKNOWN = "ab" * 32
BITCOIN_CALLS: list[dict[str, Any]] = [
    {"method": "getblockchaininfo", "params": [], "result": {"chain": "regtest", "blocks": 102, "headers": 102}},
    {"method": "getbestblockhash", "params": [], "result": BTC_TIP},
    {
        "method": "getblock",
        "params": [BTC_TIP, 1],
        "result": {"height": 102, "hash": BTC_TIP, "previousblockhash": "00" * 32, "time": 1_766_000_000,
                   "tx": ["c0" * 32, "d1" * 32], "size": 471, "weight": 1072},
    },
    {"method": "getblockstats", "params": [BTC_TIP], "result": {"txs": 2, "avgfee": 2820, "minfee": 2820, "maxfee": 2820}},
    {"method": "getblockhash", "params": [999], "error": {"code": -8, "message": "Block height out of range"}},
    {"method": "getblock", "params": [BTC_UNKNOWN, 1], "error": {"code": -5, "message": "Block not found"}},
]


# The EVM chains explorerlab adds on top of chainlab, with their mainnet chain IDs.
NEW_EVM = {"arbitrum": 42161, "optimism": 10, "base": 8453, "avalanche": 43114}
ALL_NETWORKS = ["bitcoin", "litecoin", "dogecoin", "ethereum", "bnb", "polygon", "arbitrum", "optimism",
                "base", "avalanche", "solana"]
LTC_ADDRESS = bech32.encode_segwit("ltc", 0, bytes(range(20)))
DOGE_ADDRESS = base58.encode_check(bytes([30]) + bytes(range(20)))
LITECOIN_CALLS: list[dict[str, Any]] = [
    {"method": "getblockchaininfo", "params": [], "result": {"chain": "main", "blocks": 2_900_000, "headers": 2_900_000}},
    {"method": "scantxoutset", "params": ["start", [f"addr({LTC_ADDRESS})"]],
     "result": {"success": True, "total_amount": 1.25, "height": 2_900_000,
                "unspents": [{"txid": "aa" * 32, "vout": 0, "amount": 1.25, "height": 2_899_990}]}},
]
# A Dogecoin node from before scantxoutset: every unrecorded method is "method not found".
DOGECOIN_CALLS: list[dict[str, Any]] = [
    {"method": "getblockchaininfo", "params": [], "result": {"chain": "main", "blocks": 5_500_000, "headers": 5_500_000}},
]


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _command() -> list[str]:
    script = shutil.which("explorerlab", path=str(Path(sys.executable).parent))
    return [script] if script else [sys.executable, "-m", "explorerlab"]


def _run(*args: str, cwd: Path, timeout: float = 60) -> subprocess.CompletedProcess[str]:
    env = {key: value for key, value in os.environ.items() if key not in {"PYTHONPATH", "EXPLORERLAB_WEB"}}
    return subprocess.run(
        [*_command(), *args], cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout
    )


def _no_traceback(result: subprocess.CompletedProcess[str]) -> None:
    assert "Traceback" not in result.stdout + result.stderr, result.stderr


# -- nodes and a config -------------------------------------------------------
class Nodes:
    def __init__(self) -> None:
        self.evm_a, self.port_a = mockevm.start_in_thread()
        self.evm_b, self.port_b = mockevm.start_in_thread()
        self.evm_fork, self.port_fork = mockevm.start_in_thread(seed="split", fork_at=3)
        self.solana, self.port_solana = mocknode.start_in_thread()
        self.bitcoin = FakeNode(BITCOIN_CALLS)
        self.litecoin = FakeNode(LITECOIN_CALLS)
        self.dogecoin = FakeNode(DOGECOIN_CALLS)
        self.layer2 = {key: mockevm.start_in_thread(chain_id=chain_id) for key, chain_id in NEW_EVM.items()}
        self.dead = f"http://127.0.0.1:{_free_port()}"

    def url(self, port: int) -> str:
        return f"http://127.0.0.1:{port}"

    def config(self) -> dict[str, Any]:
        return {
            "networks": list(ALL_NETWORKS),
            "chains": {
                "bitcoin": {"endpoint": self.bitcoin.url},
                "litecoin": {"endpoint": self.litecoin.url},
                "dogecoin": {"endpoint": self.dogecoin.url},
                **{key: {"endpoint": self.url(port)} for key, (_, port) in self.layer2.items()},
                # A dead node first: the answer must come from the second one,
                # and the page must say it fell back.
                "ethereum": {"endpoints": [self.dead, self.url(self.port_a)]},
                # Two nodes that agree to height 2 and split from height 3.
                "bnb": {"endpoints": [self.url(self.port_b), self.url(self.port_fork)]},
                "polygon": {"endpoint": self.url(self.port_a)},
                "solana": {"endpoint": self.url(self.port_solana)},
            },
            # explorerlab has a Polygon spec (chain 137); this entry replaces it, as a
            # devnet or a fork would, and points it at a node that answers 31337.
            "chain_specs": [
                {"key": "polygon", "kind": "evm", "name": "Polygon", "symbol": "POL", "network": "devnet",
                 "default_endpoint": self.url(self.port_a), "decimals": 18, "chain_id": mockevm.CHAIN_ID,
                 "finality_depth": 128},
            ],
        }

    def close(self) -> None:
        for server in (self.evm_a, self.evm_b, self.evm_fork, self.solana,
                       *(server for server, _ in self.layer2.values())):
            server.shutdown()
            server.server_close()
        for node in (self.bitcoin, self.litecoin, self.dogecoin):
            node.close()


@pytest.fixture(scope="module")
def nodes() -> Iterator[Nodes]:
    started = Nodes()
    yield started
    started.close()


@pytest.fixture()
def workdir(tmp_path: Path, nodes: Nodes) -> Path:
    """A directory outside the checkout, holding a config for the nodes above."""
    (tmp_path / "explorerlab.json").write_text(json.dumps(nodes.config(), indent=2), encoding="utf-8")
    return tmp_path


# -- the command line -----------------------------------------------------------
def test_version_from_both_entry_points(tmp_path: Path) -> None:
    import explorerlab

    script = _run("--version", cwd=tmp_path)
    module = subprocess.run(
        [sys.executable, "-m", "explorerlab", "--version"], cwd=tmp_path, capture_output=True, text=True
    )
    assert script.returncode == 0 and module.returncode == 0
    assert script.stdout.strip() == module.stdout.strip() == f"explorerlab {explorerlab.__version__}"


def test_the_package_under_test_is_the_one_intended() -> None:
    import explorerlab

    location = Path(explorerlab.__file__).resolve()
    if INSTALLED:
        assert ROOT / "src" not in location.parents, f"testing the checkout, not the wheel: {location}"
        assert (location.parent / "web" / "index.html").is_file(), "the wheel carries no front end"
    else:
        assert location.parent.name == "explorerlab"


def test_no_command_prints_usage_and_exits_2(tmp_path: Path) -> None:
    result = _run(cwd=tmp_path)
    assert result.returncode == 2
    assert "serve" in result.stdout and "check" in result.stdout


def test_check_asks_every_node_and_says_where_it_fell_back(workdir: Path) -> None:
    result = _run("check", "--config", "explorerlab.json", cwd=workdir)
    _no_traceback(result)
    assert result.returncode == 0, result.stdout + result.stderr
    rows = {line.split()[0]: line.split() for line in result.stdout.splitlines()[1:] if line.strip()}
    assert list(rows) == ALL_NETWORKS
    assert all(row[1] == "ok" for row in rows.values())
    assert rows["bitcoin"][2] == "102"
    assert rows["ethereum"][2] == str(mockevm.HEIGHT)
    assert rows["ethereum"][-1] == "yes"  # the dead node came first
    assert rows["bnb"][-1] == "no"


def test_check_json_is_machine_readable(workdir: Path, nodes: Nodes) -> None:
    result = _run("check", "--config", "explorerlab.json", "--json", cwd=workdir)
    assert result.returncode == 0
    payload = json.loads(result.stdout)
    ethereum = next(entry for entry in payload["networks"] if entry["chain"] == "ethereum")
    assert ethereum["status"]["fallback"] is True
    assert [attempt["ok"] for attempt in ethereum["status"]["attempts"]] == [False, True]
    assert payload["unknown_networks"] == []


def test_check_exits_1_when_a_node_is_down_and_does_not_call_it_a_fallback(workdir: Path, nodes: Nodes) -> None:
    config = nodes.config()
    config["chains"]["solana"] = {"endpoint": nodes.dead}
    (workdir / "down.json").write_text(json.dumps(config), encoding="utf-8")
    result = _run("check", "--config", "down.json", cwd=workdir)
    _no_traceback(result)
    assert result.returncode == 1
    solana = next(line for line in result.stdout.splitlines() if line.startswith("solana"))
    assert solana.split()[1] == "down"
    assert solana.split()[-1] == "no"
    assert "Connection refused" in result.stdout or "cannot reach" in result.stdout


def test_check_names_a_network_it_cannot_show(workdir: Path, nodes: Nodes) -> None:
    config = nodes.config()
    config["networks"].append("gnosis")
    (workdir / "extra.json").write_text(json.dumps(config), encoding="utf-8")
    result = _run("check", "--config", "extra.json", cwd=workdir)
    assert "gnosis" in result.stdout and "no chain spec" in result.stdout


def test_the_example_config_in_the_repository_loads(tmp_path: Path) -> None:
    shutil.copy(ROOT / "explorerlab.example.json", tmp_path / "example.json")
    result = _run("check", "--config", "example.json", "--json", cwd=tmp_path, timeout=120)
    _no_traceback(result)
    payload = json.loads(result.stdout)
    assert [entry["chain"] for entry in payload["networks"]] == ALL_NETWORKS


@pytest.mark.parametrize(
    ("args", "contents", "expected"),
    [
        (["check", "--config", "missing.json"], None, "no config file at"),
        (["check", "--config", "bad.json"], "{bad", "not valid JSON"),
        (["check", "--config", "bad.json"], "[1, 2]", "top level must be a JSON object"),
        (["serve", "--port", "70000"], None, "is not a port number"),
        (["serve", "--port", "http"], None, "is not a port number"),
        (["serve", "--config", "missing.json"], None, "no config file at"),
    ],
)
def test_bad_input_is_one_line_of_error_not_a_traceback(
    tmp_path: Path, args: list[str], contents: str | None, expected: str
) -> None:
    if contents is not None:
        (tmp_path / "bad.json").write_text(contents, encoding="utf-8")
    result = _run(*args, cwd=tmp_path)
    _no_traceback(result)
    assert result.returncode in {1, 2}
    assert expected in result.stderr


def test_serve_without_a_front_end_says_where_it_looked(workdir: Path) -> None:
    result = _run("serve", "--config", "explorerlab.json", "--port", str(_free_port()),
                  "--web-root", str(workdir / "nowhere"), cwd=workdir)
    _no_traceback(result)
    assert result.returncode == 1
    assert "no built front end at" in result.stderr


def test_serve_on_a_port_in_use_is_an_error_not_a_traceback(workdir: Path, nodes: Nodes) -> None:
    web = _fake_web(workdir)
    result = _run("serve", "--config", "explorerlab.json", "--port", str(nodes.port_a), "--web-root", str(web),
                  cwd=workdir)
    _no_traceback(result)
    assert result.returncode == 1
    assert "error:" in result.stderr


# -- the server -------------------------------------------------------------------
def _fake_web(directory: Path) -> Path:
    web = directory / "web"
    (web / "static").mkdir(parents=True, exist_ok=True)
    (web / "index.html").write_text("<!doctype html><div id=root></div><script src=/static/app.js></script>")
    (web / "static" / "app.js").write_text("console.log('explorerlab')")
    return web


class Served:
    def __init__(self, port: int, workdir: Path, process: subprocess.Popen[str]) -> None:
        self.port = port
        self.workdir = workdir
        self.process = process

    def request(
        self, method: str, path: str, *, headers: dict[str, str] | None = None
    ) -> tuple[int, dict[str, str], bytes]:
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        try:
            connection.request(method, path, headers={"Host": f"127.0.0.1:{self.port}", **(headers or {})})
            response = connection.getresponse()
            return response.status, {k.lower(): v for k, v in response.getheaders()}, response.read()
        finally:
            connection.close()

    def get(self, path: str) -> tuple[int, Any]:
        status, _, body = self.request("GET", path)
        return status, json.loads(body)

    def post(self, path: str, **headers: str) -> tuple[int, Any]:
        status, _, body = self.request("POST", path, headers=headers)
        return status, json.loads(body)


@pytest.fixture(scope="module")
def served(nodes: Nodes, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Served]:
    workdir = tmp_path_factory.mktemp("served")
    (workdir / "explorerlab.json").write_text(json.dumps(nodes.config(), indent=2), encoding="utf-8")
    port = _free_port()
    args = ["serve", "--config", "explorerlab.json", "--port", str(port)]
    if not INSTALLED:
        # From a checkout the front end may not be built; the wheel carries its own.
        args += ["--web-root", str(_fake_web(workdir))]
    env = {key: value for key, value in os.environ.items() if key not in {"PYTHONPATH", "EXPLORERLAB_WEB"}}
    process = subprocess.Popen([*_command(), *args], cwd=workdir, env=env,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    server = Served(port, workdir, process)
    deadline = time.monotonic() + 30
    while True:
        with contextlib.suppress(OSError):  # not listening yet: try again until the deadline
            if server.request("GET", "/api/version")[0] == 200:
                break
        if process.poll() is not None or time.monotonic() > deadline:
            process.kill()
            raise AssertionError(f"serve did not start: {process.communicate()}")
        time.sleep(0.1)
    yield server
    process.terminate()
    try:
        process.wait(timeout=10)
    except subprocess.TimeoutExpired:  # pragma: no cover
        process.kill()


def test_the_page_and_its_assets_come_from_this_process_with_the_hardened_headers(served: Served) -> None:
    status, headers, body = served.request("GET", "/")
    assert status == 200
    assert headers["content-type"].startswith("text/html")
    assert headers["cache-control"] == "no-store"
    assert "default-src 'self'" in headers["content-security-policy"]
    script = re.search(r'src="?(/static/[^" >]+)', body.decode())
    assert script, body[:200]
    asset_status, _, _ = served.request("GET", script.group(1))
    assert asset_status == 200
    if INSTALLED:
        assert b'id="root"' in body  # the real build, from inside the wheel


def test_version_says_read_only(served: Served) -> None:
    status, payload = served.get("/api/version")
    assert status == 200 and payload["read_only"] is True


def test_networks_reports_every_chain_and_the_fallback(served: Served) -> None:
    status, payload = served.get("/api/networks")
    assert status == 200
    states = {entry["chain"]: entry["status"] for entry in payload["networks"]}
    assert {chain: state["state"] for chain, state in states.items()} == dict.fromkeys(states, "ok")
    assert states["ethereum"]["fallback"] is True
    assert states["bnb"]["fallback"] is False


@pytest.mark.parametrize("chain", ["bitcoin", "ethereum", "solana", *NEW_EVM])
def test_the_latest_block_link_on_the_network_page_opens_on_every_chain(served: Served, chain: str) -> None:
    status, payload = served.get(f"/api/network/{chain}/block/latest")
    assert status == 200, payload
    expected = {"bitcoin": 102, "solana": mocknode.LAST_SLOT}.get(chain, mockevm.HEIGHT)
    assert payload["block"]["height"] == expected


@pytest.mark.parametrize(("chain", "chain_id"), [*NEW_EVM.items(), ("polygon", mockevm.CHAIN_ID)])
def test_each_added_evm_chain_checks_it_is_talking_to_that_chain(served: Served, chain: str, chain_id: int) -> None:
    status, payload = served.get(f"/api/network/{chain}")
    assert status == 200, payload
    assert payload["kind"] == "evm" and payload["chain_id"] == chain_id
    assert payload["status"]["chain_id"] == chain_id
    assert payload["status"]["chain_id_matches"] is True


def test_an_evm_chain_pointed_at_the_wrong_node_says_so(tmp_path: Path, nodes: Nodes) -> None:
    config = tmp_path / "wrong.json"
    config.write_text(json.dumps({"networks": ["arbitrum"],
                                  "chains": {"arbitrum": {"endpoint": nodes.url(nodes.port_a)}}}))
    result = _run("check", "--config", str(config), "--json", cwd=tmp_path)
    status = json.loads(result.stdout)["networks"][0]["status"]
    assert status["chain_id"] == mockevm.CHAIN_ID and status["expected_chain_id"] == 42161
    assert status["chain_id_matches"] is False


def test_a_litecoin_address_reads_its_utxo_set(served: Served) -> None:
    status, payload = served.get(f"/api/network/litecoin/address/{LTC_ADDRESS}")
    assert status == 200, payload
    assert payload["account"]["balance"]["formatted"] == "1.25"
    assert payload["account"]["balance"]["symbol"] == "LTC"
    assert payload["account"]["utxo_count"] == 1


def test_a_node_without_scantxoutset_is_named_not_reported_down(served: Served) -> None:
    status, payload = served.get(f"/api/network/dogecoin/address/{DOGE_ADDRESS}")
    assert status == 409, payload
    assert "no scantxoutset" in payload["error"]["message"]


@pytest.mark.parametrize(("chain", "address"), [("litecoin", LTC_ADDRESS), ("dogecoin", DOGE_ADDRESS)])
def test_search_recognises_litecoin_and_dogecoin_addresses(served: Served, chain: str, address: str) -> None:
    status, payload = served.get(f"/api/search?chain={chain}&q={address}")
    assert status == 200 and payload["kind"] == "address"


@pytest.mark.parametrize(
    "path",
    [
        "/api/network/bitcoin/block/999",
        f"/api/network/bitcoin/block/{BTC_UNKNOWN}",
        "/api/network/ethereum/block/999",
        "/api/network/solana/block/7",
        "/api/network/ethereum/tx/0x" + "ee" * 32,
    ],
)
def test_something_that_is_not_on_the_chain_is_a_404_not_a_node_failure(served: Served, path: str) -> None:
    status, payload = served.get(path)
    assert status == 404, payload
    assert payload["error"]["type"] == "not_found"


def test_an_evm_block_with_a_big_fee_averages_exactly(served: Served) -> None:
    status, payload = served.get("/api/network/polygon/block/4")
    assert status == 200
    chain = mockevm.Chain()
    fees = [
        int(chain.receipts[txid]["gasUsed"], 16) * int(chain.receipts[txid]["effectiveGasPrice"], 16)
        for txid in chain.blocks[4]["transactions"]
    ]
    assert max(fees) > 2**53
    fee = payload["block"]["fee"]
    assert fee["samples"] == 2
    assert fee["average"] == str(sum(fees) // 2)
    assert fee["note"] == "average over every transaction receipt in the block"


def test_an_empty_evm_block_used_zero_gas(served: Served) -> None:
    status, payload = served.get("/api/network/polygon/block/0")
    assert status == 200
    assert payload["block"]["gas"]["utilization"] == 0.0
    assert "no transactions" in payload["block"]["fee"]["note"]


def test_a_transaction_shows_its_receipt_and_fee(served: Served) -> None:
    chain = mockevm.Chain()
    txid = chain.blocks[2]["transactions"][0]
    status, payload = served.get(f"/api/network/polygon/tx/{txid}")
    assert status == 200
    transaction = payload["transaction"]
    assert transaction["status"] == "confirmed"
    assert transaction["details"]["input"]["selector"] == mockevm.TRANSFER_SELECTOR
    assert len(transaction["details"]["logs"]) == 1
    receipt = chain.receipts[txid]
    assert transaction["fee"]["amount"] == str(int(receipt["gasUsed"], 16) * int(receipt["effectiveGasPrice"], 16))


def test_an_evm_address_scans_exactly_the_range_it_says(served: Served) -> None:
    status, payload = served.get(f"/api/network/polygon/address/{mockevm.TOKEN}?logs=1&range=2")
    assert status == 200
    logs = payload["account"]["logs"]
    assert (logs["from_block"], logs["to_block"]) == (mockevm.HEIGHT - 1, mockevm.HEIGHT)
    assert {item["block"] for item in logs["items"]} == {mockevm.HEIGHT - 1, mockevm.HEIGHT}
    assert payload["account"]["contract"]["is_contract"] is True


def test_a_node_that_refuses_a_wide_log_scan_still_shows_the_address(tmp_path: Path) -> None:
    server = mockevm._server(0, mockevm.Chain(height=mockevm.MAX_LOG_RANGE + 600))
    import threading

    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        from explorerlab.app import ExplorerApp

        config = tmp_path / "wide.json"
        config.write_text(json.dumps({"networks": ["ethereum"], "chains": {
            "ethereum": {"endpoint": f"http://127.0.0.1:{server.server_address[1]}"}}}))
        app = ExplorerApp(config_path=config)
        status, payload = app.handle("GET", f"/api/network/ethereum/address/{mockevm.TOKEN}",
                                     {"logs": ["1"], "range": ["5000"]})
        assert status == 200, payload
        assert payload["account"]["logs"]["state"] == "error"
        assert "max block range" in payload["account"]["logs"]["reason"]
        assert payload["account"]["balance"] is not None
        app.close()
    finally:
        server.shutdown()
        server.server_close()


def test_a_solana_address_reports_its_data_size(served: Served) -> None:
    status, payload = served.get("/api/network/solana/address/11111111111111111111111111111111")
    assert status == 200
    assert payload["account"]["account"]["data_len"] == 0
    assert payload["account"]["history"]["state"] == "native"


def test_search_asks_the_node_which_a_hash_is(served: Served) -> None:
    chain = mockevm.Chain()
    block_hash = chain.blocks[2]["hash"]
    txid = chain.blocks[2]["transactions"][0]
    assert served.get(f"/api/search?chain=polygon&q={block_hash}")[1]["kind"] == "block"
    assert served.get(f"/api/search?chain=polygon&q={txid}")[1]["kind"] == "transaction"
    assert served.get(f"/api/search?chain=polygon&q={mockevm.SENDER}")[1]["kind"] == "address"
    status, payload = served.get("/api/search?chain=polygon&q=vitalik.eth")
    assert status == 400 and "no ENS registry" in payload["error"]["message"]
    status, payload = served.get("/api/search?chain=polygon&q=0x" + "ee" * 32)
    assert status == 400 and "neither a block nor a transaction" in payload["error"]["message"]


def test_search_on_a_dead_node_says_the_node_is_down_not_that_nothing_matched(tmp_path: Path, nodes: Nodes) -> None:
    from explorerlab.app import ExplorerApp

    config = tmp_path / "dead.json"
    config.write_text(json.dumps({"networks": ["ethereum"], "chains": {"ethereum": {"endpoint": nodes.dead}}}))
    app = ExplorerApp(config_path=config)
    status, payload = app.handle("GET", "/api/search", {"chain": ["ethereum"], "q": ["0x" + "ee" * 32]})
    assert status == 503
    assert "neither" not in payload["error"]["message"]
    app.close()


def test_quorum_agrees_before_the_split_and_disagrees_after(served: Served) -> None:
    status, before = served.get("/api/network/bnb/quorum?call=block&value=2")
    assert status == 200 and before["agree"] is True and before["answered"] == 2
    status, after = served.get("/api/network/bnb/quorum?call=block&value=4")
    assert status == 200 and after["agree"] is False
    assert len(after["groups"]) == 2


def test_quorum_with_one_answer_is_not_a_comparison(served: Served) -> None:
    status, payload = served.get("/api/network/ethereum/quorum?call=blockNumber")
    assert status == 200
    assert payload["answered"] == 1 and payload["agree"] is None


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("call=balance&value=0x1234", 400),
        ("call=block&value=0xnothex", 400),
        ("call=tx&value=12", 400),
        ("call=send&value=1", 400),
    ],
)
def test_quorum_refuses_a_malformed_question_before_asking_any_node(served: Served, query: str, expected: int) -> None:
    status, _ = served.get(f"/api/network/bnb/quorum?{query}")
    assert status == expected


def test_quorum_is_refused_on_a_chain_that_is_not_evm(served: Served) -> None:
    assert served.get("/api/network/solana/quorum")[0] == 409


def test_the_readme_quorum_example_runs_as_written(served: Served) -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    match = re.search(r"curl '?http://127\.0\.0\.1:8090(/api/network/[^' ]+quorum[^' ]*)", readme)
    assert match, "the README's quorum example is gone"
    status, payload = served.get(match.group(1))
    assert status == 200
    assert {"agree", "answered", "groups", "summaries"} <= set(payload)


# -- the one write, and what guards it ---------------------------------------------
def test_another_site_cannot_post_and_a_rebound_host_cannot_read(served: Served) -> None:
    status, payload = served.post("/api/config?chain=ethereum&endpoint=http://127.0.0.1:9",
                                  Origin="http://evil.example")
    assert status == 403
    status, _, _ = served.request("GET", "/api/networks", headers={"Host": "evil.example"})
    assert status == 421


def test_a_hosted_provider_cannot_be_saved_from_the_page(served: Served) -> None:
    before = (served.workdir / "explorerlab.json").read_text()
    status, payload = served.post("/api/config?chain=ethereum&endpoint=https://mainnet.infura.io/v3/key")
    assert status == 403 and payload["error"]["type"] == "policy"
    assert (served.workdir / "explorerlab.json").read_text() == before


def test_the_page_can_change_the_endpoint_list_and_the_file_follows(served: Served, nodes: Nodes) -> None:
    url = nodes.url(nodes.port_b)
    status, payload = served.post(f"/api/config?chain=polygon&endpoint={url}")
    assert status == 200
    saved = json.loads((served.workdir / "explorerlab.json").read_text())
    assert saved["chains"]["polygon"]["endpoints"] == [url]
    assert served.get("/api/network/polygon/block/latest")[0] == 200


@pytest.mark.parametrize(
    ("method", "path", "expected"),
    [
        ("POST", "/api/network/ethereum/block/1", 405),
        ("POST", "/api/networks", 405),
        ("POST", "/static/app.js", 405),
        ("GET", "/api/config/anything", 404),
        ("DELETE", "/api/config", 501),
    ],
)
def test_nothing_else_writes(served: Served, method: str, path: str, expected: int) -> None:
    status, _, _ = served.request(method, path)
    assert status == expected
