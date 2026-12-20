"""The README's figures and numbers are drawn from the code: this keeps them so."""

from __future__ import annotations

import importlib.util
import re
import sys
import xml.dom.minidom
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _figures():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location("explorerlab_tools_figures", ROOT / "tools" / "figures.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look their module up by name
    spec.loader.exec_module(module)
    return module


def test_the_figures_and_the_readme_numbers_match_the_code() -> None:
    figures = _figures()
    stale = [path.name for path, content in figures.render().items()
             if not path.exists() or path.read_text(encoding="utf-8") != content]
    assert not stale, f"run `python tools/figures.py`: out of date: {stale}"


def test_every_figure_is_well_formed_svg_that_respects_reduced_motion() -> None:
    for path in sorted((ROOT / "assets").glob("*.svg")):
        document = xml.dom.minidom.parse(str(path))
        assert document.documentElement.tagName == "svg"
        text = path.read_text(encoding="utf-8")
        assert "prefers-reduced-motion" in text, path.name
        assert "http://" not in text.replace("http://www.w3.org/2000/svg", ""), path.name


def test_the_readme_shows_every_figure_and_links_nothing_that_does_not_exist() -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for path in sorted((ROOT / "assets").glob("*.svg")):
        assert f"assets/{path.name}" in readme, path.name
    for target in re.findall(r'(?:src|href)="((?!https?:)[^"#]+)"', readme):
        assert (ROOT / target).exists(), target
    for target in re.findall(r"\]\(((?!https?:)[^)#]+)\)", readme):
        assert (ROOT / target).exists(), target


def test_the_readme_claims_no_pip_install_from_pypi() -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "pip install explorerlab" not in readme
    assert "not on PyPI" in readme
