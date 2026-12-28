"""Serve the explorer.

The HTTP layer is chainlab's: a ThreadingHTTPServer that answers loopback names
only, refuses cross-site POSTs, sends no-store and a strict Content-Security-
Policy, and serves static files from a directory it is given. This module adds
nothing to that except the location of the built front end, so there is one
hardened server in the family rather than two that drift apart.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path
from typing import cast

from chainlab.api.server import ApiServer, make_server

from explorerlab.app import ExplorerApp


def default_web_root() -> Path:
    """Where the built front end lives.

    ``$EXPLORERLAB_WEB`` if set; then the copy packaged in the wheel; then the
    checkout's ``web/dist``, but only when this really is a checkout, so an
    installed package does not point at a directory that cannot exist.
    """
    override = os.environ.get("EXPLORERLAB_WEB")
    if override:
        return Path(override).expanduser()
    here = Path(__file__).resolve()
    packaged = here.parent / "web"
    if (packaged / "index.html").is_file():
        return packaged
    checkout = here.parents[2]
    if (checkout / "pyproject.toml").is_file():
        return checkout / "web" / "dist"
    return packaged


def build(
    app: ExplorerApp,
    host: str = "127.0.0.1",
    port: int = 8090,
    *,
    web_root: str | Path | None = None,
) -> ApiServer:
    root = Path(web_root) if web_root else default_web_root()
    if not (root / "index.html").is_file():
        raise FileNotFoundError(
            f"no built front end at {root}: run `npm ci && npm run build` in web/, "
            "or pass --web-root"
        )
    return make_server(app, host, port, web_root=root)


def serve(
    app: ExplorerApp,
    host: str = "127.0.0.1",
    port: int = 8090,
    *,
    web_root: str | Path | None = None,
    on_ready: Callable[[tuple[str, int]], None] | None = None,
) -> None:
    # build() binds the socket, so on_ready runs with the address actually
    # bound (the port the OS picked, when port=0), before serving starts.
    server = build(app, host, port, web_root=web_root)
    print(f"explorerlab on http://{host}:{port}  (Ctrl-C to stop)", flush=True)
    print("read-only: this process holds no keys and sends no transactions", flush=True)
    if on_ready is not None:
        on_ready(cast("tuple[str, int]", server.server_address))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nstopping")
    finally:
        server.server_close()
        app.close()
