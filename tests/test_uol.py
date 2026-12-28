"""A configuration written by UOL: ``uol explorer`` turns a program's nodes into this file.

``tests/fixtures/uol-wallet.json`` is the output of ``uol explorer
examples/wallet.en.uol`` in the UOL repository, committed as it came out: the
explorer has to show exactly the five networks that program reads, from the
nodes it declares, and say which program the file came from.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from explorerlab.app import ExplorerApp
from explorerlab.chains import load_explorer_config

FIXTURE = Path(__file__).parent / "fixtures" / "uol-wallet.json"


def _copy(tmp_path: Path) -> Path:
    path = tmp_path / "explorerlab.json"
    shutil.copyfile(FIXTURE, path)
    return path


def test_the_networks_are_the_programs_nodes_in_order(tmp_path: Path) -> None:
    app = ExplorerApp(config_path=_copy(tmp_path))
    assert app.networks() == ["bitcoin", "ethereum", "bnb", "polygon", "solana"]
    assert app.unknown_networks() == []


def test_each_network_reads_the_nodes_the_program_declares(tmp_path: Path) -> None:
    config = load_explorer_config(_copy(tmp_path), must_exist=True)
    assert config.chain("bitcoin").endpoints == ("http://127.0.0.1:8332",)
    # the program's fallback is the explorer's second endpoint
    assert config.chain("ethereum").endpoints == ("http://127.0.0.1:8545", "http://127.0.0.1:8546")
    assert config.chain("solana").endpoints == ("http://127.0.0.1:8899",)


def test_the_file_holds_no_credential(tmp_path: Path) -> None:
    text = FIXTURE.read_text(encoding="utf-8").lower()
    for word in ("cookie", "password", "username", "auth", "phrase", "secret"):
        assert word not in text, word
    config = load_explorer_config(_copy(tmp_path), must_exist=True)
    assert all(config.chain(key).cookie_file is None for key in ("bitcoin", "ethereum"))


def test_the_config_route_says_which_program_wrote_the_file(tmp_path: Path) -> None:
    app = ExplorerApp(config_path=_copy(tmp_path))
    status, payload = app.handle("GET", "/api/config")
    assert status == 200
    origin = payload["generated_by"]
    assert origin["tool"] == "uol explorer"
    assert origin["program"] == "wallet.en.uol"
    assert len(origin["sha256"]) == 64
    assert origin["edited"] is False


def test_an_endpoint_changed_from_the_page_marks_the_file_edited(tmp_path: Path) -> None:
    path = _copy(tmp_path)
    app = ExplorerApp(config_path=path)
    status, payload = app.handle("POST", "/api/config", {"chain": ["bitcoin"], "endpoint": ["http://127.0.0.1:18443"]})
    assert status == 200
    assert payload["generated_by"]["edited"] is True
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["generated_by"]["edited"] is True
    assert saved["chains"]["bitcoin"]["endpoints"] == ["http://127.0.0.1:18443"]


def test_a_hand_written_file_has_no_origin(tmp_path: Path) -> None:
    path = tmp_path / "explorerlab.json"
    path.write_text(json.dumps({"chains": {"ethereum": {"endpoint": "http://127.0.0.1:8545"}}}), encoding="utf-8")
    status, payload = ExplorerApp(config_path=path).handle("GET", "/api/config")
    assert status == 200
    assert payload["generated_by"] is None


def test_an_origin_that_is_not_plain_text_is_not_shown(tmp_path: Path) -> None:
    path = tmp_path / "explorerlab.json"
    path.write_text(json.dumps({"generated_by": {"tool": ["x"], "program": {"a": 1}},
                                "chains": {"ethereum": {"endpoint": "http://127.0.0.1:8545"}}}), encoding="utf-8")
    assert ExplorerApp(config_path=path).generated_by() is None
