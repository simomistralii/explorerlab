"""The chains the explorer adds on top of chainlab, and how a config file can change them."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from chainlab.chains import CHAIN_SPECS
from chainlab.errors import ConfigError

from explorerlab.app import ExplorerApp
from explorerlab.chains import DEFAULT_NETWORKS, EXPLORER_SPECS, load_explorer_config


def test_every_default_network_has_a_spec_and_a_local_endpoint(tmp_path: Path) -> None:
    config = load_explorer_config(tmp_path / "none.json")
    for key in DEFAULT_NETWORKS:
        assert key in config.specs, key
        assert config.chain(key).endpoints[0].startswith("http://127.0.0.1:"), key
    assert len(DEFAULT_NETWORKS) == len(set(DEFAULT_NETWORKS)) == 11


def test_the_explorer_adds_only_chains_chainlab_does_not_define() -> None:
    assert not set(EXPLORER_SPECS) & set(CHAIN_SPECS)
    assert {spec.chain_id for spec in EXPLORER_SPECS.values()} == {137, 42161, 10, 8453, 43114}
    assert all(spec.kind == "evm" and spec.decimals == 18 for spec in EXPLORER_SPECS.values())


def test_endpoints_for_an_added_chain_come_from_its_chains_entry(tmp_path: Path) -> None:
    path = tmp_path / "c.json"
    path.write_text(json.dumps({"chains": {"base": {"endpoints": ["http://127.0.0.1:1", "http://localhost:2"]}}}))
    chain = load_explorer_config(path).chain("base")
    assert chain.endpoints == ("http://127.0.0.1:1", "http://localhost:2")


def test_a_chain_specs_entry_replaces_the_explorers_own(tmp_path: Path) -> None:
    path = tmp_path / "c.json"
    path.write_text(json.dumps({"chain_specs": [{
        "key": "arbitrum", "kind": "evm", "name": "Arbitrum Sepolia", "symbol": "ETH", "network": "testnet",
        "default_endpoint": "http://127.0.0.1:7000", "decimals": 18, "chain_id": 421614}]}))
    config = load_explorer_config(path)
    assert config.spec("arbitrum").chain_id == 421614
    assert config.chain("arbitrum").endpoint == "http://127.0.0.1:7000"


def test_allow_nonlocal_must_be_a_real_boolean_for_an_added_chain_too(tmp_path: Path) -> None:
    path = tmp_path / "c.json"
    path.write_text(json.dumps({"chains": {"avalanche": {"allow_nonlocal": "false"}}}))
    with pytest.raises(ConfigError):
        load_explorer_config(path)


def test_the_app_shows_every_default_network_without_a_config_file(tmp_path: Path) -> None:
    app = ExplorerApp(config_path=tmp_path / "missing.json")
    assert app.networks() == list(DEFAULT_NETWORKS)
    status, payload = app.handle("GET", "/api/config")
    assert status == 200
    assert [entry["chain"] for entry in payload["chains"]] == list(DEFAULT_NETWORKS)


@pytest.mark.parametrize(
    ("chain", "address"),
    [("litecoin", "ltc1qqqqsyqcyq5rqwzqfpg9scrgwpugpzysn3s44dy"),
     ("bitcoin", "bcrt1qqqqsyqcyq5rqwzqfpg9scrgwpugpzysnard0ew")],
)
def test_a_bitcoin_family_adapter_validates_addresses_for_its_own_chain(
    tmp_path: Path, chain: str, address: str
) -> None:
    from chainlab.tx import btc_tx

    app = ExplorerApp(config_path=tmp_path / "missing.json")
    adapter = app.adapter(chain)
    btc_tx.address_to_script_pubkey(address, adapter.network, adapter._params)  # does not raise
