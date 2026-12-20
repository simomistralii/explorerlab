"""The chains this explorer knows, and the config that points at your nodes.

chainlab ships specs for Bitcoin, Litecoin, Dogecoin, Ethereum, BNB Smart
Chain, Solana and Cosmos. An EVM chain is nothing but a spec (a chain ID, a
symbol, an endpoint), so the explorer adds the EVM chains people run nodes for
here, rather than asking every user to declare them in ``chain_specs``:
Polygon, Arbitrum One, OP Mainnet, Base and the Avalanche C-Chain.

A ``chain_specs`` entry in the config file with the same key still wins, so a
devnet, a testnet or a fork is one entry away, exactly as in chainlab.

Every default endpoint is on this machine. The explorer reads only nodes you
run; these are the addresses a node usually listens on, not a service.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from chainlab import config as chainlab_config
from chainlab.chains import EVM, ChainSpec
from chainlab.config import ChainConfig, Config, load_config
from chainlab.errors import ConfigError

#: The networks the explorer shows when the config file does not list its own,
#: in the order of the network selector.
DEFAULT_NETWORKS = (
    "bitcoin",
    "litecoin",
    "dogecoin",
    "ethereum",
    "bnb",
    "polygon",
    "arbitrum",
    "optimism",
    "base",
    "avalanche",
    "solana",
)

#: EVM chains chainlab has no built-in spec for. Mainnet chain IDs, so the
#: status line says plainly when the node behind an endpoint is another chain.
EXPLORER_SPECS: dict[str, ChainSpec] = {
    spec.key: spec
    for spec in (
        ChainSpec(
            key="polygon", kind=EVM, name="Polygon PoS", symbol="POL", network="mainnet",
            default_endpoint="http://127.0.0.1:8547", decimals=18, chain_id=137, finality_depth=128,
            notes="bor; the node's own finalized tag is used where it answers one",
        ),
        ChainSpec(
            key="arbitrum", kind=EVM, name="Arbitrum One", symbol="ETH", network="mainnet",
            default_endpoint="http://127.0.0.1:8549", decimals=18, chain_id=42161, finality_depth=0,
            notes="nitro node; finality follows Ethereum, read from the node's finalized tag",
        ),
        ChainSpec(
            key="optimism", kind=EVM, name="OP Mainnet", symbol="ETH", network="mainnet",
            default_endpoint="http://127.0.0.1:8550", decimals=18, chain_id=10, finality_depth=0,
            notes="op-geth; finality follows Ethereum, read from the node's finalized tag",
        ),
        ChainSpec(
            key="base", kind=EVM, name="Base", symbol="ETH", network="mainnet",
            default_endpoint="http://127.0.0.1:8551", decimals=18, chain_id=8453, finality_depth=0,
            notes="an OP Stack node; finality follows Ethereum, read from the node's finalized tag",
        ),
        ChainSpec(
            key="avalanche", kind=EVM, name="Avalanche C-Chain", symbol="AVAX", network="mainnet",
            default_endpoint="http://127.0.0.1:9650/ext/bc/C/rpc", decimals=18, chain_id=43114,
            finality_depth=1, notes="avalanchego's C-Chain endpoint; blocks are final once accepted",
        ),
    )
}


def _read(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}  # load_config has already said what is wrong with it
    return payload if isinstance(payload, dict) else {}


def load_explorer_config(path: str | Path | None = None, *, must_exist: bool = False) -> Config:
    """chainlab's config, plus the explorer's EVM chains.

    chainlab reads the file, applies its environment overrides and builds every
    chain it has a spec for, including the ones declared in ``chain_specs``.
    The explorer's own specs are then added for any key chainlab did not
    define, with their endpoints read from the same ``chains`` entry, by
    chainlab's own rules, so a chain behaves the same whoever defined it.
    """
    config = load_config(path, must_exist=must_exist)
    config_path = Path(path).expanduser() if path else chainlab_config.default_config_path()
    raw = _read(config_path)
    found = raw.get("chains")
    entries: dict[str, Any] = found if isinstance(found, dict) else {}
    specs = dict(config.specs)
    chains = dict(config.chains)
    for key, spec in EXPLORER_SPECS.items():
        if key in specs:
            continue  # chainlab's spec, or the file's own chain_specs entry, wins
        entry = entries.get(key, {})
        if not isinstance(entry, Mapping):
            raise ConfigError(f"{config_path}: chains.{key} must be an object")
        chains[key] = _chain_config(key, dict(entry), spec, config_path, raw)
        specs[key] = spec
    return Config(chains=chains, database=config.database, specs=specs)


def _chain_config(
    key: str, entry: dict[str, Any], spec: ChainSpec, config_path: Path, raw: Mapping[str, Any]
) -> ChainConfig:
    """One chain's endpoints and credentials, by exactly the rules chainlab uses."""
    env = chainlab_config._env
    endpoints = chainlab_config._endpoints(key, entry, spec.default_endpoint, config_path)
    global_nonlocal = chainlab_config._truthy(env("ALLOW_NONLOCAL")) or chainlab_config._flag(
        raw.get("allow_nonlocal"), "allow_nonlocal"
    )
    upper = key.upper()
    return ChainConfig(
        key=key,
        endpoint=endpoints[0],
        endpoints=endpoints,
        username=env(f"{upper}_USERNAME") or entry.get("username"),
        password=env(f"{upper}_PASSWORD") or entry.get("password"),
        cookie_file=env(f"{upper}_COOKIE_FILE") or entry.get("cookie_file"),
        allow_nonlocal=chainlab_config._flag(entry.get("allow_nonlocal"), f"chains.{key}.allow_nonlocal")
        or global_nonlocal,
    )
