# Security and the honest limits

This explorer reads from nodes you run. That shapes what it can and cannot
protect.

## What is checked, in code

* **One endpoint policy.** Every request goes through chainlab's `JsonRpcClient`,
  which refuses a scheme that is not http/https, refuses 44 named hosted
  providers and explorers, and refuses a host that is not this machine unless
  the chain's config says `allow_nonlocal`. The check runs before a socket opens.
* **No redirects, no proxies.** A node that answers 3xx is an error, because
  following it would send the request (and its credentials) to a host the policy
  never saw. `HTTP(S)_PROXY` is ignored for the same reason.
* **Read-only.** There is no key in this repository, no signing code, and no
  broadcast path. `tests/test_no_third_party.py` and the route tests check that
  the only non-GET route is the config editor.
* **One origin.** The browser talks to this process and nothing else: no CDN, no
  font host, no analytics. The CSP chainlab sends is `default-src 'self'`,
  `connect-src 'self'`, `frame-ancestors 'none'`.
* **Loopback only.** chainlab's HTTP server answers requests addressed to a
  loopback name and refuses a cross-site POST, which is what stops a page you
  happen to visit from reading your node's data through DNS rebinding.
* **The config editor runs the policy first.** `POST /api/config` refuses a
  hosted provider and a non-local endpoint before it writes anything.

## What this cannot do

* **It cannot make a node honest.** Quorum mode shows you when two nodes
  disagree; it cannot tell you which one is right.
* **It cannot list what a node does not index.** Bitcoin and EVM nodes keep no
  address index. The address page says so instead of showing an empty list that
  looks like "no transactions".
* **It does not protect your node.** Exposing a node's RPC to the internet is a
  separate decision with its own consequences; this explorer expects to reach it
  on loopback or your own network.
* **It is unaudited.** Treat it as software you should read before pointing it
  at a node that matters.

## Reporting a vulnerability

Use GitHub's private vulnerability reporting: the **Security** tab of this repository,
then **Report a vulnerability**. If that button is not shown, email **iamsimoka@gmail.com** with the
subject `[security] explorerlab`. Please do not open a public issue for a vulnerability.
A wrong value or a crash with no security consequence is welcome as a normal issue.

The [shared security policy](https://github.com/simomistralii/.github/blob/main/SECURITY.md) says what to include and what happens next.
