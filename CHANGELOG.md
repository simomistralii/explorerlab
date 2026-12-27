## Unreleased

### Added

- A config file written by UOL. `uol explorer program.uol --out explorerlab.json`
  turns the nodes a UOL program declares into this file, so the explorer reads
  exactly the chains and nodes that program trusts. The file says which
  program wrote it (`generated_by`: the tool, the file name and its SHA-256);
  `/api/config` shows that, and marks it `edited` once an endpoint is changed
  from the page. Nothing else changes: the file holds no credential, and the
  explorer still holds no key.

## 0.2.1 (2026-12-21)

Documentation only: 0.2.0's PyPI page carried the pre-release README, which
described installing from a checkout. No code changed.

# Changelog

## 0.2.0

### Added

- A wheel that carries its own front end: the built page ships inside the
  package, so `pip install explorerlab` needs no node and no npm. CI builds the
  wheel and the sdist that way, installs the wheel into a clean environment and
  runs the end-to-end tests against it.
- The README says what that means for each artifact: a wheel and an sdist built
  after `tools/bundle_web.py` carry the page; one built from a checkout that has
  not run it carries no page at all, and `serve` refuses to start with the
  missing path and the build command.
- Six more chains, eleven in all: Litecoin and Dogecoin (chainlab's specs) and
  Arbitrum One, OP Mainnet, Base and the Avalanche C-Chain, with Polygon now
  built in rather than declared in the example config. The EVM specs live in
  `explorerlab.chains`; a `chain_specs` entry with the same key still replaces
  one. No change to chainlab was needed.
- `tools/mockevm.py --chain-id`, so a synthetic node can answer as any EVM chain.

### Fixed

- A Bitcoin-family adapter was built without its network and version bytes, so
  it validated every address as a regtest Bitcoin address: a mainnet Bitcoin,
  Litecoin or Dogecoin address was refused.
- An address page on a node without `scantxoutset` reported the node as down; it
  now says the node lacks that call (a 409).
- The address page offered the log scan only on ethereum, bnb and polygon by
  name; it now offers it on every EVM chain.


## Review (pull request 8)

### Fixed

- "Open the latest block" on the Network page failed on Bitcoin (a 503) and
  Solana (a 400). `block/latest` now works on every chain: `getbestblockhash` on
  Bitcoin, the newest slot with a block on Solana.
- A view could not tell a node saying "no" from a node that is down. chainlab's
  fallback client wraps every JSON-RPC error in `AllEndpointsFailed`, so the
  `except RpcError` branches never ran: a node refusing a wide `eth_getLogs`
  scan, or `getAccountInfo`, took the whole address page down, and a search on
  an unreachable node answered "neither a block nor a transaction". The views
  now read the codes each endpoint answered with.
- Something that is not on the chain (a height past the tip, an unknown block
  hash, slot or transaction) is a 404, not a 400 or a 503.
- The EVM average fee went through a float and drifted once a fee passed 2**53
  wei; it is now exact. An empty block reports 0% gas used instead of nothing,
  and the fee note says how many receipts it really averaged.
- An `effectiveGasPrice` of 0 was replaced by the transaction's `gasPrice`.
- Bitcoin `getblockstats` was asked by height, so a block opened by the hash of
  a stale block showed another block's fees; it is asked by hash, and its sample
  count leaves the coinbase out, as its figures do.
- A coinbase transaction no longer blames missing input values on `txindex`.
- Solana `data_len` was the number of keys in the parsed JSON; it is the
  account's data size in bytes.
- The address log scan covered one block more than it said, and to `latest`
  rather than the tip it reported.
- A chain whose every endpoint failed was shown as a fallback.
- `explorerlab check --config missing.json` silently used the built-in
  endpoints; it is now an error. `check` exits 1 when a network is down, names
  networks the config lists without a chain spec, and `--port` is checked.
  A port already in use is an error line, not a traceback.
- Quorum refuses a malformed address or hash with a 400 before asking any node.
- `POST` to a static file or to a read-only API route is a 405, and
  `/api/config/<anything>` is a 404.

### Added

- `python -m explorerlab`.
- End-to-end tests that run the command from outside the checkout against nodes
  on 127.0.0.1, and again in CI against the built wheel.
- `tools/mockevm.py`, a synthetic EVM devnet that can fork, for development and
  the tests; `tools/bundle_web.py`, which puts the front end inside the wheel.
- CodeQL, Dependabot, issue and pull request templates.
- README figures drawn from the code by `tools/figures.py`, checked by a test.

## 0.1.0

First release: a read-only explorer for Bitcoin, Ethereum, BNB Smart Chain,
Polygon and Solana that reads only from nodes you configure.

### Added

- Network selector with per-chain connection state, the endpoint that answered,
  the endpoints tried before it and why each failed.
- Block view with height, hash, parent, time, transaction count, size, the EVM
  gas fields and an average fee that says how many receipts it averaged.
- Transaction view with sender, recipient, value, fee and status, plus Bitcoin
  inputs and outputs, EVM calldata, selector and receipt logs, and Solana
  instructions and program logs.
- Address view with native balance, contract code and its keccak-256 hash, the
  Bitcoin UTXO set, Solana account info, and recent transactions where the node
  indexes them. Where it does not, the page says which call would be needed.
- Search that resolves a height, a block hash, a transaction hash, an address or
  an ENS name, asking the node which of block and transaction a hash is.
- Quorum mode: the same read-only call asked of every endpoint in parallel, with
  agreement, split groups and per-endpoint digests.
- An RPC page that edits the endpoint list, running the endpoint policy before
  it writes.

### Built on

- chainlab 0.3.0, which gained several endpoints per chain, `FallbackClient`
  provenance and `quorum_call` for this.
