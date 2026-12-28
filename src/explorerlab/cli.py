"""``explorerlab``: serve the explorer, or check what it can reach."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from urllib.parse import quote

from chainlab.config import default_config_path
from chainlab.errors import ChainlabError

from explorerlab import __version__
from explorerlab.app import ExplorerApp


def _app(args: argparse.Namespace) -> ExplorerApp:
    if args.config:
        # A file named on the command line must exist: falling back to the
        # built-in endpoints would explore some other set of nodes than the
        # one asked for, and say nothing.
        path = Path(args.config).expanduser()
        if not path.is_file():
            raise FileNotFoundError(f"no config file at {path}")
        return ExplorerApp(config_path=path)
    return ExplorerApp(config_path=default_config_path())


def _print_url(app: ExplorerApp, address: tuple[str, int]) -> None:
    """Print the exact URL of the current block, for a script to read.

    Called once the server is bound, so the port is the bound one even when
    ``--port 0`` asked the OS to pick. The network is the first configured
    one that answered, at the height it answered with; when none answered
    there is no height to print, so say that instead of inventing one.
    """
    host, port = address
    if host in ("0.0.0.0", ""):
        host = "127.0.0.1"
    elif host == "::":
        host = "::1"
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    try:
        networks = app.networks_payload()["networks"]
    except Exception as exc:  # noqa: BLE001 - a failed probe must not stop serving
        print(f"--print-url: could not ask the networks: {exc}", file=sys.stderr, flush=True)
        return
    for entry in networks:
        status = entry["status"]
        height = status.get("height")
        if status.get("state") == "ok" and height is not None:
            chain = quote(str(entry["chain"]), safe="")
            print(f"http://{host}:{port}/#/{chain}/block/{height}", flush=True)
            return
    print("--print-url: no network answered, so there is no block URL to print",
          file=sys.stderr, flush=True)


def _serve(args: argparse.Namespace) -> int:
    from explorerlab.server import serve

    app = _app(args)
    on_ready = (lambda address: _print_url(app, address)) if args.print_url else None
    serve(app, args.host, args.port, web_root=args.web_root, on_ready=on_ready)
    return 0


def _check(args: argparse.Namespace) -> int:
    """Exit 0 when every network answered, 1 when one did not, so a script can tell."""
    app = _app(args)
    try:
        payload = app.networks_payload()
    finally:
        app.close()
    unknown = app.unknown_networks()
    healthy = bool(payload["networks"]) and all(
        entry["status"].get("state") == "ok" for entry in payload["networks"]
    )
    if args.json:
        print(json.dumps({**payload, "unknown_networks": unknown}, indent=2))
        return 0 if healthy else 1
    print(f"{'network':<10} {'state':<6} {'height':>12}  {'endpoint':<28} fallback")
    for entry in payload["networks"]:
        status = entry["status"]
        state = status.get("state", "unknown")
        height = status.get("height")
        endpoint = status.get("endpoint") or (entry["endpoints"][0] if entry["endpoints"] else "")
        fallback = "yes" if status.get("fallback") else "no"
        shown = "" if height is None else str(height)
        print(f"{entry['chain']:<10} {state:<6} {shown:>12}  {endpoint:<28} {fallback}")
        if state != "ok" and status.get("error"):
            print(f"{'':<10} {status['error']}")
    for name in unknown:
        print(f"{name:<10} skipped: listed in networks, but the config has no chain spec for it")
    if not payload["networks"]:
        print("no networks to check: the config lists none that it defines", file=sys.stderr)
        return 1
    return 0 if healthy else 1


def _port(text: str) -> int:
    if not (text.isascii() and text.isdigit()) or not 0 <= int(text) <= 65535:
        raise argparse.ArgumentTypeError(f"{text!r} is not a port number (0 to 65535)")
    return int(text)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="explorerlab",
        description="A trustless multi-chain block explorer: your nodes, no explorer API.",
    )
    parser.add_argument("--version", action="version", version=f"explorerlab {__version__}")
    sub = parser.add_subparsers(dest="command")

    serve_parser = sub.add_parser("serve", help="serve the explorer and its API")
    serve_parser.add_argument("--host", default="127.0.0.1")
    serve_parser.add_argument("--port", type=_port, default=8090)
    serve_parser.add_argument("--config", default=None)
    serve_parser.add_argument("--web-root", default=None)
    serve_parser.add_argument(
        "--print-url",
        action="store_true",
        help="once bound, also print the exact URL of the current block on the "
        "first network that answers, for scripts",
    )
    serve_parser.set_defaults(func=_serve)

    check_parser = sub.add_parser("check", help="ask every configured node for its height")
    check_parser.add_argument("--config", default=None)
    check_parser.add_argument("--json", action="store_true")
    check_parser.set_defaults(func=_check)

    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 2
    try:
        return int(args.func(args))
    except ChainlabError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        # A missing config or front end, a port already in use, an unreadable file.
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
