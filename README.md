<div align="center">

<img src="assets/banner.svg" alt="explorerlab: a trustless multi-chain block explorer that reads only from your own nodes" width="100%">

[![CI](https://github.com/simomistralii/explorerlab/actions/workflows/ci.yml/badge.svg)](https://github.com/simomistralii/explorerlab/actions/workflows/ci.yml)
[![CodeQL](https://github.com/simomistralii/explorerlab/actions/workflows/codeql.yml/badge.svg)](https://github.com/simomistralii/explorerlab/actions/workflows/codeql.yml)
![Python 3.10 to 3.13](https://img.shields.io/badge/python-3.10%20%E2%86%92%203.13-22d3ee?style=flat-square)
![React + TypeScript](https://img.shields.io/badge/front%20end-React%20%2B%20TypeScript-a78bfa?style=flat-square)
![read-only](https://img.shields.io/badge/keys%20held-0-34d399?style=flat-square)
![MIT](https://img.shields.io/badge/licence-MIT-f472b6?style=flat-square)

**Blocks, transactions and addresses on eleven chains (Bitcoin, Litecoin, Dogecoin, Ethereum, BNB Smart Chain,**
**Polygon, Arbitrum, Optimism, Base, Avalanche and Solana), read only from the nodes _you_ configure.**
No explorer API · no hosted indexer · no telemetry · no keys · no transaction ever sent.

</div>

<!-- figures:stats -->
| chains | hosts refused by name | keys held | Python tests | front-end tests |
| :---: | :---: | :---: | :---: | :---: |
| **11** | **44** (17 explorers, 27 hosted RPC) | **0** | **135** (65 end to end) | **10** |
<!-- /figures:stats -->

```console
$ explorerlab check
network    state        height  endpoint                     fallback
bitcoin    ok              102  127.0.0.1:18443              no
litecoin   ok              205  127.0.0.1:9332               no
dogecoin   ok              150  127.0.0.1:22555              no
ethereum   ok                5  127.0.0.1:8545               no
bnb        ok                5  127.0.0.1:8546               no
polygon    ok                5  127.0.0.1:8547               no
arbitrum   ok                5  127.0.0.1:8549               no
optimism   ok                5  127.0.0.1:8550               no
base       ok                5  127.0.0.1:8551               no
avalanche  ok                5  127.0.0.1:9650/ext/bc/C/rpc  no
solana     ok             1044  127.0.0.1:8899               no
```

(A run against local test nodes on each chain's default port: the synthetic
EVM and Solana nodes in `tools/`, and three stub UTXO nodes.)

`check` exits 0 when every network answered and 1 when one did not, so a
script or a cron job can tell.

## ⟡ What it refuses

| | |
| --- | --- |
| **Explorer APIs** | etherscan, bscscan, polygonscan, solscan, blockchair, mempool.space, blockstream.info, blockscout and the rest of chainlab's list: refused by name, before a socket opens |
| **Hosted RPC** | infura, alchemy, quicknode, moralis, chainstack, ankr, publicnode, llamarpc, helius and the rest of chainlab's list (the counts are in the table above, read from the code) |
| **Any other machine** | an endpoint that is not `127.0.0.1`, `localhost` or `::1` is refused unless that chain's config sets `allow_nonlocal` |
| **Writes** | the explorer holds no key and has no code path that signs or broadcasts; the only write it can make is to its own config file |

Those rules live in [chainlab](https://github.com/simomistralii/chainlab), the
library this explorer is built on: one endpoint policy, one JSON-RPC client,
one hardened HTTP server. This repository adds the views, the search, the
routing, the connection state, the fallback display and the quorum comparison,
and does not fork the adapters.

<img src="assets/architecture.svg" alt="browser to explorerlab to chainlab to your nodes; explorer APIs, hosted RPC and writes refused before a socket opens" width="100%">

## ⟡ Quick start

explorerlab is on PyPI. `pip install explorerlab` gives you the CLI, the JSON
API and the browser UI, and pip fetches
[chainlab](https://pypi.org/project/chainlab/) 0.3.0 or later with it.

```bash
pip install explorerlab
cp explorerlab.example.json explorerlab.json   # then edit the endpoints
explorerlab check --config explorerlab.json    # asks each node for its height
explorerlab serve --config explorerlab.json    # http://127.0.0.1:8090

# from a checkout instead, if you want to change the code:
git clone https://github.com/simomistralii/explorerlab
cd explorerlab && pip install -e . && cd web && npm ci && npm run build && cd ..
```

`python -m explorerlab` works as well as the `explorerlab` command.
`explorerlab serve --print-url` keeps the usual startup lines and adds one
more once the server is bound: the exact URL of the current block on the
first network that answers (for example
`http://127.0.0.1:8090/#/ethereum/block/12345`), for scripts. If no network
answers, it says so on stderr instead of inventing a height.

**From a UOL program.** [UOL](https://github.com/simomistralii/uol) writes this
file from the nodes a program declares, so the explorer shows exactly what that
program reads, from the nodes it trusts:

```bash
uol explorer wallet.uol --out explorerlab.json   # one network per node, fallback URLs kept
explorerlab serve --config explorerlab.json
```

The file names the program and its SHA-256 (`generated_by`, shown by
`/api/config`, and marked `edited` once you change an endpoint from the page).
It holds no key and no credential: node credentials stay in this explorer's
environment, as they do for a file you write by hand.

Two nodes is all you need to see the interesting part:

```bash
anvil --port 8545 & anvil --port 8548 &
# explorerlab.json: "ethereum": {"endpoints": ["http://127.0.0.1:8545", "http://127.0.0.1:8548"]}
```

No node at hand? `tools/mockevm.py` and `tools/mocknode.py` serve a small
synthetic EVM devnet and Solana localnet on `127.0.0.1` (they say so in
`web3_clientVersion` and `getVersion`); two `mockevm` instances with different
`--seed` and `--fork-at` agree up to a height and split after it, which is what
quorum mode is for.

<details>
<summary><b>A wheel that carries its own front end</b></summary>

```bash
cd web && npm ci && npm run build && cd ..
python tools/bundle_web.py       # copies web/dist into the package
python -m build                  # dist/explorerlab-*.whl, front end inside
```

An installed wheel serves the page from inside the package; a checkout serves
`web/dist`; `--web-root` or `$EXPLORERLAB_WEB` overrides both. CI builds the
wheel this way, installs it into a clean environment and runs the end-to-end
tests against it.

What that means for you: a wheel built this way, and the sdist built from the
same tree, both carry the built page, so an install of the package needs no node
and no npm. A wheel or sdist built from a checkout that has not run
`bundle_web.py` carries no page at all, and `serve` refuses to start with the
missing path and the build command rather than serving a blank screen.

</details>

## ⟡ What each chain can show

<img src="assets/chains.svg" alt="capability grid: blocks, transactions, balance, address history, events, quorum and names for each chain" width="100%">

<details>
<summary><b>Every page, in detail</b></summary>

**Network.** Which endpoint answered, in what order the others were tried, how
long each took and why a fallback happened. What the adapter can and cannot do
comes from `capabilities()`, not from a promise in a README.

**Block.** Height, hash, parent, time, transaction count, size, and the gas
fields an EVM node reports (used, limit, base fee, utilisation) with the average
fee it can actually compute: gas used times the price each transaction paid,
sampled over the block's receipts and labelled with how many were sampled.

**Transaction.** Sender, recipient, value, fee and status, then the chain's own
detail: Bitcoin inputs and outputs with values from the node's prevout data,
EVM calldata, selector and receipt logs, Solana instructions and program logs.

**Address.** Native balance, contract code (with its keccak-256 code hash) and
nonce on EVM, the UTXO set on Bitcoin, owner and lamports on Solana. Recent
transactions where the node can answer them, and a plain explanation where it
cannot:

| chain | address history |
| --- | --- |
| Solana | **native**: `getSignaturesForAddress`, then `getTransaction` for direction and amount |
| Bitcoin | **not possible**: Bitcoin Core keeps no address index. `scantxoutset` gives the UTXO set, which is the balance and the unspent outputs, not the history |
| EVM | **not possible**: no standard JSON-RPC call lists an address's transactions. Contract events can be read with `eth_getLogs` over a bounded range, and the page offers exactly that, saying what it is |

**Search.** A height, a block hash, a transaction hash, an address, or a name.
Only the node can say whether a 64-character hash is a block or a transaction,
so the explorer asks: `eth_getBlockByHash`, then `eth_getTransactionByHash`.
ENS resolves through `eth_call` against the registry
`0x00000000000C2E074eC69A0dFb2997BA6C7d2e1e` with a namehash computed here, and
says so plainly when the node has no registry (a devnet has none).

**Quorum.** The same read-only question to every endpoint of an EVM chain, side by
side: see *The quorum API, by hand* below.

</details>

<details>
<summary><b>Configuration</b></summary>

`explorerlab.json`, the same shape chainlab uses:

```json
{
  "networks": ["bitcoin", "litecoin", "ethereum", "arbitrum", "solana", "gnosis"],
  "chains": {
    "bitcoin": {"endpoint": "http://127.0.0.1:18443", "cookie_file": "~/.bitcoin/regtest/.cookie"},
    "litecoin": {"endpoint": "http://127.0.0.1:9332"},
    "ethereum": {"endpoints": ["http://127.0.0.1:8545", "http://127.0.0.1:8548"]},
    "arbitrum": {"endpoint": "http://127.0.0.1:8549"},
    "solana": {"endpoint": "http://127.0.0.1:8899"},
    "gnosis": {"endpoint": "http://127.0.0.1:8552"}
  },
  "chain_specs": [
    {"key": "gnosis", "kind": "evm", "name": "Gnosis", "symbol": "xDAI", "network": "mainnet",
     "default_endpoint": "http://127.0.0.1:8552", "decimals": 18, "chain_id": 100, "finality_depth": 0}
  ]
}
```

Without `"networks"` the explorer shows all eleven chains. Bitcoin, Litecoin,
Dogecoin, Ethereum, BNB Smart Chain and Solana are chainlab's specs; Polygon,
Arbitrum One, OP Mainnet, Base and the Avalanche C-Chain are explorerlab's, in
`src/explorerlab/chains.py`, with their mainnet chain IDs and a local default
endpoint each. Any other EVM chain is one `chain_specs` entry (Gnosis above),
and an entry with a built-in key replaces it, which is how a devnet, a testnet
or a fork is pointed at. The status line compares the node's `eth_chainId` with
the spec's, so an endpoint that is really another chain says so.

A Litecoin or Dogecoin address is checked against that chain's own version
bytes and bech32 prefix. Its balance and unspent outputs come from
`scantxoutset`; a node built before Bitcoin Core 0.17 has none, and the page
says that rather than reporting the node down.

Endpoints are tried top to bottom. `POST /api/config?chain=ethereum&endpoint=…`
(the RPC page in the UI) rewrites the list, running the same policy first, so a
hosted provider cannot be saved from the page either.

</details>

## ⟡ How it is built

```
browser ── same origin only ──▶ explorerlab (Python)  ──▶ chainlab ──▶ your nodes
                                  routes, views, search,
                                  quorum, static files
```

* `src/explorerlab/app.py`: routing as a pure function, so every route is tested
  without a socket. Something that is not on the chain is a 404, a node that
  cannot be reached is a 503, and the two are never confused.
* `src/explorerlab/views.py`: one view per chain kind, pure over the adapter's
  answers, collecting the provenance of every call it makes.
* `src/explorerlab/search.py`: shape first, then the node; ENS by `eth_call`.
* `src/explorerlab/server.py`: chainlab's hardened HTTP server (loopback names
  only, cross-site POSTs refused, no-store, strict CSP) pointed at the built
  front end.
* `web/`: React + TypeScript, built with Vite into `web/dist`. The browser talks
  to this process and nothing else; there is no CDN, no font host and no
  analytics, and `tests/test_no_third_party.py` fails if that changes.

## ⟡ Tests

<img src="assets/tests.svg" alt="test counts per file" width="100%">

```console
$ python -m pytest        # unit and end-to-end tests, no network
$ cd web && npm test      # vitest + jsdom
$ python tools/figures.py --check   # the figures and the numbers above match the code
```

The unit tests replay recorded node answers through the real chainlab
adapters. The end-to-end tests (`tests/test_e2e.py`) run the `explorerlab`
command from a directory outside the checkout, against nodes listening on
`127.0.0.1`: `check` and its exit codes, bad input, then a real `serve` process
read over HTTP: every chain's latest block, each added EVM chain checking it is
talking to that chain, a Litecoin UTXO set, a Dogecoin node without
`scantxoutset`, 404 for what is not on the chain, an
exact fee average past 2<sup>53</sup> wei, a log scan that a node refuses, a
fallback, a quorum that agrees and one that splits, the DNS-rebinding and
cross-site guards, and the config editor refusing a hosted provider. CI runs
them on Python 3.10 to 3.13 and again against the built wheel.

The whole stack was also run against a real `bitcoind` regtest, four `anvil`
devnets (one of them deliberately unreachable, two of them deliberately
disagreeing) and a recorded Solana localnet.

<details>
<summary><b>The quorum API, by hand</b></summary>

Ask every endpoint for a chain the same read-only question, in parallel, and
compare the answers:

```console
$ curl 'http://127.0.0.1:8090/api/network/bnb/quorum?call=block&value=3'
{ "agree": false, "answered": 2,
  "groups": {"4b2f6f738fc76202": ["127.0.0.1:8546"], "7ba59eb7de5b2efc": ["127.0.0.1:8545"]},
  "summaries": [{"endpoint": "127.0.0.1:8546", "summary": {"number": 3, "hash": "0x3b2f…", …}}, …] }
```

`agree` is `true` when every endpoint that answered returned the same value,
`false` when they split, and `null` when fewer than two answered, because one
answer is not a comparison. `call` is one of `blockNumber`, `block`, `balance`,
`code` and `tx`; a malformed value (an address that is not one, a hash that is
not 64 hex digits) is refused with a 400 before any node is asked. Quorum is
read-only by construction: the allowlist in chainlab refuses
`eth_sendRawTransaction` and friends before a socket opens.

</details>

<details>
<summary><b>A block as Markdown, by hand</b></summary>

Add `?format=markdown` to a block route and the answer carries the same fields
the block page shows — height, hash, parent, time, transactions, gas and fee
where the chain has them, and the source endpoint — as Markdown in its
`markdown` field, ready to paste into a review or an issue:

```console
$ curl 'http://127.0.0.1:8090/api/network/ethereum/block/3?format=markdown'
```

`format=json` (or no `format` at all) is the payload the page itself reads;
any other format is refused with a 400 before a node is asked.

</details>

## ⟡ Limits, plainly

* **A browser is not a hardware wallet**, and this is not a wallet at all: no
  keys, nothing to protect but the config file.
* **Address history on Bitcoin and EVM needs an indexer.** This explorer will
  not pretend otherwise; the page says which call it would need and what it
  costs.
* **Solana in this repository's own test environment** is a recorded localnet
  node (`tools/mocknode.py`), because no validator runs on the machine it was
  built on. The adapter is chainlab's, tested against responses recorded from a
  real validator; the mock exists so the Solana path can be exercised end to
  end without one.
* **Quorum compares answers, not consensus.** Two nodes agreeing is evidence
  they are in the same state; it is not proof the state is right.
* **Unaudited.** Read the code before you trust it with a node that matters.

## Licence

MIT.
