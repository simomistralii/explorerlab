"""``explorerlab serve --print-url``: one exact, script-readable URL line."""

from __future__ import annotations

import argparse
from typing import Any

import pytest

from explorerlab import cli, server


class FakeApp:
    def __init__(self, networks: list[dict[str, Any]]) -> None:
        self._networks = networks
        self.closed = False

    def networks_payload(self) -> dict[str, Any]:
        return {"networks": self._networks}

    def close(self) -> None:
        self.closed = True


def _args(**overrides: Any) -> argparse.Namespace:
    values: dict[str, Any] = {
        "config": None,
        "host": "127.0.0.1",
        "port": 0,
        "web_root": None,
        "print_url": True,
    }
    values.update(overrides)
    return argparse.Namespace(**values)


def test_print_url_uses_the_bound_port_and_the_first_answering_network(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    app = FakeApp(
        [
            {"chain": "bitcoin", "status": {"state": "down", "height": None}},
            {"chain": "ethereum", "status": {"state": "ok", "height": 12345}},
        ]
    )
    monkeypatch.setattr(cli, "_app", lambda args: app)

    def fake_serve(app_arg: Any, host: str, port: int, *, web_root: Any = None, on_ready: Any = None) -> None:
        # The real serve() calls this only after build() has bound the socket,
        # so the port here is the bound one, not the requested 0.
        assert on_ready is not None
        on_ready(("127.0.0.1", 49152))

    monkeypatch.setattr(server, "serve", fake_serve)

    assert cli._serve(_args()) == 0
    assert capsys.readouterr().out == "http://127.0.0.1:49152/#/ethereum/block/12345\n"


def test_print_url_says_so_when_no_network_answered(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    app = FakeApp([{"chain": "bitcoin", "status": {"state": "down", "height": None}}])
    monkeypatch.setattr(cli, "_app", lambda args: app)

    def fake_serve(app_arg: Any, host: str, port: int, *, web_root: Any = None, on_ready: Any = None) -> None:
        on_ready(("127.0.0.1", 8090))

    monkeypatch.setattr(server, "serve", fake_serve)

    assert cli._serve(_args(port=8090)) == 0
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "no network answered" in captured.err


def test_without_print_url_nothing_extra_is_printed(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    app = FakeApp([{"chain": "ethereum", "status": {"state": "ok", "height": 1}}])
    monkeypatch.setattr(cli, "_app", lambda args: app)
    seen: dict[str, Any] = {}

    def fake_serve(app_arg: Any, host: str, port: int, *, web_root: Any = None, on_ready: Any = None) -> None:
        seen["on_ready"] = on_ready

    monkeypatch.setattr(server, "serve", fake_serve)

    assert cli._serve(_args(print_url=False)) == 0
    assert seen["on_ready"] is None
    assert capsys.readouterr().out == ""


def test_serve_keeps_its_output_and_calls_on_ready_after_binding(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    events: list[str] = []

    class FakeServer:
        server_address = ("127.0.0.1", 49152)

        def serve_forever(self) -> None:
            events.append("serve_forever")

        def server_close(self) -> None:
            events.append("server_close")

    def fake_build(app: Any, host: str, port: int, *, web_root: Any = None) -> FakeServer:
        events.append("build")  # build() is what binds the socket
        return FakeServer()

    monkeypatch.setattr(server, "build", fake_build)
    app = FakeApp([])

    server.serve(
        app,  # type: ignore[arg-type]
        "127.0.0.1",
        0,
        on_ready=lambda address: events.append(f"on_ready {address[0]}:{address[1]}"),
    )

    assert events == ["build", "on_ready 127.0.0.1:49152", "serve_forever", "server_close"]
    assert capsys.readouterr().out == (
        "explorerlab on http://127.0.0.1:0  (Ctrl-C to stop)\n"
        "read-only: this process holds no keys and sends no transactions\n"
    )
    assert app.closed
