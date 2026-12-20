"""Draw the README's figures from the code, and keep its numbers current.

    python tools/figures.py           # rewrite assets/*.svg and the README's stats block
    python tools/figures.py --check   # exit 1 if either is out of date (CI runs this as a test)

Nothing in a figure is typed in by hand. The chains are the explorer's
DEFAULT_NETWORKS read through chainlab's specs; what each chain can show comes
from its adapter's ``capabilities()`` and the explorer's own rules (quorum and
ENS are EVM-only in app.py and search.py); the refused-host count is
``len(chainlab.rpc.BLOCKED_HOST_PATTERNS)``; the test counts come from
``pytest --collect-only`` and the vitest files. Change the code and the
figures, and the test that compares them, follow.

Standard library only, deterministic output (no dates, no random), so a
re-run on an unchanged tree is a no-op.
"""

from __future__ import annotations

import argparse
import math
import re
import subprocess
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "assets"
README = ROOT / "README.md"

sys.path.insert(0, str(ROOT / "src"))

from chainlab.adapters import BitcoinAdapter, EvmAdapter, SolanaAdapter  # noqa: E402
from chainlab.chains import CHAIN_SPECS, EVM  # noqa: E402
from chainlab.rpc import BLOCKED_HOST_PATTERNS  # noqa: E402

from explorerlab import __version__  # noqa: E402
from explorerlab.chains import DEFAULT_NETWORKS, EXPLORER_SPECS  # noqa: E402

FONT = "ui-monospace,SFMono-Regular,Menlo,Consolas,monospace"
SANS = "-apple-system,Segoe UI,Helvetica,Arial,sans-serif"
INK = "#e6edf7"
DIM = "#8b9bb4"
CYAN = "#22d3ee"
VIOLET = "#a78bfa"
PINK = "#f472b6"
RED = "#fb7185"
GREEN = "#34d399"
CHAIN_COLOURS = {
    "bitcoin": "#f7931a",
    "ethereum": "#8a92f8",
    "bnb": "#f0b90b",
    "polygon": "#a46cf5",
    "solana": "#14f195",
    "litecoin": "#a9bcd9",
    "dogecoin": "#d4b44a",
    "arbitrum": "#28a0f0",
    "optimism": "#ff4d5e",
    "base": "#4d8bff",
    "avalanche": "#ff6b6b",
}
EXPLORERS = ("scan.io", "scan.com", "scan.org", "blockchair", "mempool", "blockstream", "blockchain.info",
             "blockscout", "solana.fm", "solanaexplorer", "explorer.", "btc.com", "snowtrace")


# -- facts, read from the code -------------------------------------------------
@dataclass(frozen=True)
class Chain:
    key: str
    name: str
    symbol: str
    kind: str
    capabilities: dict[str, str]

    @property
    def colour(self) -> str:
        return CHAIN_COLOURS.get(self.key, CYAN)


class _NoNode:
    """capabilities() is static: an adapter can say what it does without a node."""

    endpoint = None

    def call(self, *args: object) -> object:  # pragma: no cover - never reached
        raise AssertionError("capabilities() should not call the node")


def chains() -> list[Chain]:
    adapters = {"evm": EvmAdapter, "bitcoin": BitcoinAdapter, "solana": SolanaAdapter}
    found = []
    specs = {**CHAIN_SPECS, **EXPLORER_SPECS}  # chainlab's, then the EVM chains explorerlab adds
    for key in DEFAULT_NETWORKS:
        spec = specs[key]
        adapter = adapters[spec.kind](spec, _NoNode())
        found.append(Chain(key, spec.name, spec.symbol, spec.kind, adapter.capabilities()))
    return found


def refused() -> tuple[int, int]:
    """(explorers, hosted RPC providers) among chainlab's refused host patterns."""
    explorers = sum(1 for host in BLOCKED_HOST_PATTERNS if any(mark in host for mark in EXPLORERS))
    return explorers, len(BLOCKED_HOST_PATTERNS) - explorers


def python_tests() -> Counter[str]:
    output = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider"],
        cwd=ROOT, capture_output=True, text=True, check=True,
    ).stdout
    counts: Counter[str] = Counter()
    for line in output.splitlines():
        # -q lists node ids; -qq (pyproject adds a -q) gives "path: count".
        if "::" in line:
            counts[line.split("::", 1)[0].removeprefix("tests/")] += 1
        elif match := re.fullmatch(r"(tests/\S+\.py): (\d+)", line.strip()):
            counts[match.group(1).removeprefix("tests/")] += int(match.group(2))
    if not counts:
        raise SystemExit(f"pytest collected no tests:\n{output}")
    return counts


def web_tests() -> int:
    pattern = re.compile(r"^\s*(?:it|test)\(", re.MULTILINE)
    return sum(len(pattern.findall(path.read_text(encoding="utf-8")))
               for path in sorted((ROOT / "web" / "src").rglob("*.test.ts*")))


def cell(chain: Chain, column: str) -> tuple[str, str]:
    """(text, state) for one cell of the capability grid. state: native | explained | none."""
    caps = chain.capabilities
    if column == "blocks":
        return _method(caps.get("blocks", "")), "native"
    if column == "transactions":
        return _method(caps.get("transactions", "")), "native"
    if column == "balance":
        text = "scantxoutset" if chain.kind == "bitcoin" else _method(caps.get("balance", ""))
        return text, "native"
    if column == "history":
        if "getSignaturesForAddress" in caps.get("history", ""):
            return "getSignaturesForAddress", "native"
        return "no index: says so", "explained"
    if column == "events":
        return ("eth_getLogs", "native") if chain.kind == EVM else ("n/a", "none")
    if column == "quorum":
        return ("N nodes compared", "native") if chain.kind == EVM else ("n/a", "none")
    if column == "names":
        return ("ENS via eth_call", "native") if chain.kind == EVM else ("n/a", "none")
    raise KeyError(column)


def _method(text: str) -> str:
    match = re.search(r"\(([^)]+)\)", text)
    return match.group(1) if match else text


# -- svg helpers -----------------------------------------------------------------
def _text(x: float, y: float, body: str, *, size: int = 14, fill: str = INK, weight: int = 400,
          anchor: str = "start", font: str = FONT, extra: str = "") -> str:
    return (f'<text x="{x:g}" y="{y:g}" font-family="{font}" font-size="{size}" font-weight="{weight}" '
            f'fill="{fill}" text-anchor="{anchor}"{extra}>{escape(body)}</text>')


def _svg(width: int, height: int, title: str, body: list[str], style: str = "") -> str:
    reduced = ("@media (prefers-reduced-motion: reduce) { * { animation: none !important; } }")
    return "\n".join([
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-label="{escape(title)}">',
        f"<title>{escape(title)}</title>",
        f"<style>{style} {reduced}</style>",
        *body,
        "</svg>",
        "",
    ])


def _backdrop(width: int, height: int, ident: str) -> list[str]:
    return [
        "<defs>",
        f'<linearGradient id="{ident}-bg" x1="0" y1="0" x2="1" y2="1">'
        '<stop offset="0" stop-color="#050816"/><stop offset="0.55" stop-color="#0a1030"/>'
        '<stop offset="1" stop-color="#140a2e"/></linearGradient>',
        f'<pattern id="{ident}-grid" width="32" height="32" patternUnits="userSpaceOnUse">'
        '<path d="M32 0H0V32" fill="none" stroke="#1d2a55" stroke-width="0.6"/></pattern>',
        f'<linearGradient id="{ident}-edge" x1="0" y1="0" x2="1" y2="0">'
        f'<stop offset="0" stop-color="{CYAN}"/><stop offset="0.5" stop-color="{VIOLET}"/>'
        f'<stop offset="1" stop-color="{PINK}"/></linearGradient>',
        f'<filter id="{ident}-glow" x="-50%" y="-50%" width="200%" height="200%">'
        '<feGaussianBlur stdDeviation="4" result="b"/><feMerge><feMergeNode in="b"/>'
        '<feMergeNode in="SourceGraphic"/></feMerge></filter>',
        "</defs>",
        f'<rect width="{width}" height="{height}" rx="18" fill="url(#{ident}-bg)"/>',
        f'<rect width="{width}" height="{height}" rx="18" fill="url(#{ident}-grid)" opacity="0.55"/>',
        f'<rect x="1" y="1" width="{width - 2}" height="{height - 2}" rx="17" fill="none" '
        f'stroke="url(#{ident}-edge)" stroke-opacity="0.55"/>',
    ]


# -- the figures -------------------------------------------------------------------
def banner(found: list[Chain], tests: int) -> str:
    width, height = 1200, 360
    cx, cy, radius = 940, 180, 112
    style = (
        ".spin{transform-origin:940px 180px;animation:spin 40s linear infinite}"
        ".pulse{animation:pulse 2.6s ease-in-out infinite}"
        ".flow{stroke-dasharray:6 10;animation:flow 1.6s linear infinite}"
        ".scan{animation:scan 6s linear infinite}"
        ".blink{animation:blink 1.1s steps(1) infinite}"
        "@keyframes spin{to{transform:rotate(360deg)}}"
        "@keyframes pulse{0%,100%{opacity:.35}50%{opacity:1}}"
        "@keyframes flow{to{stroke-dashoffset:-32}}"
        "@keyframes scan{0%{transform:translateY(-40px)}100%{transform:translateY(400px)}}"
        "@keyframes blink{50%{opacity:0}}"
    )
    explorers, hosted = refused()
    body = _backdrop(width, height, "b")
    body.append(f'<rect class="scan" x="0" y="0" width="{width}" height="40" fill="url(#b-edge)" opacity="0.06"/>')
    body.append(_text(56, 70, "// trustless multi-chain block explorer", size=15, fill=CYAN))
    body.append(_text(52, 142, "explorerlab", size=74, weight=700, extra=' filter="url(#b-glow)"'))
    body.append(f'<rect class="blink" x="556" y="88" width="22" height="58" fill="{CYAN}"/>')
    body.append(_text(56, 186, "Blocks, transactions and addresses, read only from", size=19, fill=DIM, font=SANS))
    body.append(_text(56, 212, "the nodes you run. No explorer API. No hosted RPC. No keys.", size=19,
                      fill=DIM, font=SANS))
    chips = [
        (f"{len(found)} chains", CYAN),
        (f"{explorers + hosted} hosts refused", RED),
        ("0 keys · 0 writes to a chain", GREEN),
        (f"{tests} tests", VIOLET),
    ]
    x = 56
    for label, colour in chips:
        chip_width = 22 + 9 * len(label)
        body.append(f'<rect x="{x}" y="250" width="{chip_width}" height="34" rx="17" fill="{colour}" '
                    f'fill-opacity="0.12" stroke="{colour}" stroke-opacity="0.7"/>')
        body.append(_text(x + chip_width / 2, 272, label, size=14, fill=colour, anchor="middle"))
        x += chip_width + 12
    body.append(_text(56, 322, f"v{__version__} · built on chainlab · Python + React · MIT", size=13, fill=DIM))
    # the ring: your nodes in the middle, one per chain around it
    body.append(f'<circle cx="{cx}" cy="{cy}" r="{radius}" fill="none" stroke="{VIOLET}" stroke-opacity="0.35" '
                'stroke-dasharray="2 7" class="spin"/>')
    body.append(f'<circle cx="{cx}" cy="{cy}" r="{radius + 26}" fill="none" stroke="{CYAN}" stroke-opacity="0.12"/>')
    for index, chain in enumerate(found):
        angle = -math.pi / 2 + 2 * math.pi * index / len(found)
        x_node = cx + radius * math.cos(angle)
        y_node = cy + radius * math.sin(angle)
        body.append(f'<line x1="{cx}" y1="{cy}" x2="{x_node:.1f}" y2="{y_node:.1f}" stroke="{chain.colour}" '
                    f'stroke-opacity="0.75" stroke-width="1.6" class="flow" style="animation-delay:-{index * 0.2:.1f}s"/>')
        body.append(f'<circle cx="{x_node:.1f}" cy="{y_node:.1f}" r="20" fill="#0b1230" stroke="{chain.colour}" '
                    f'stroke-width="2" filter="url(#b-glow)"/>')
        body.append(_text(x_node, y_node + 4, chain.symbol, size=10, weight=700, fill=chain.colour, anchor="middle"))
        # the name sits outside the ring, on the node's own spoke
        x_label = cx + (radius + 34) * math.cos(angle)
        y_label = cy + (radius + 34) * math.sin(angle) + 4
        side = math.cos(angle)
        anchor = "middle" if abs(side) < 0.3 else ("start" if side > 0 else "end")
        body.append(_text(x_label, y_label, chain.key, size=11, fill=DIM, anchor=anchor))
    body.append(f'<circle cx="{cx}" cy="{cy}" r="46" fill="{CYAN}" fill-opacity="0.08" class="pulse"/>')
    body.append(f'<circle cx="{cx}" cy="{cy}" r="34" fill="#0b1230" stroke="{CYAN}" stroke-width="2" '
                'filter="url(#b-glow)"/>')
    body.append(_text(cx, cy - 2, "YOUR", size=11, weight=700, fill=CYAN, anchor="middle"))
    body.append(_text(cx, cy + 12, "NODES", size=11, weight=700, fill=CYAN, anchor="middle"))
    return _svg(width, height, "explorerlab: a trustless multi-chain block explorer", body, style)


def architecture(found: list[Chain]) -> str:
    width, height = 1200, 430
    style = (".flow{stroke-dasharray:7 9;animation:flow 1.4s linear infinite}"
             "@keyframes flow{to{stroke-dashoffset:-32}}"
             ".deny{animation:deny 2.4s ease-in-out infinite}"
             "@keyframes deny{0%,100%{opacity:.55}50%{opacity:1}}")
    explorers, hosted = refused()
    body = _backdrop(width, height, "a")
    body.append(_text(40, 46, "// how a page is built", size=15, fill=CYAN))

    def box(x: int, y: int, w: int, h: int, colour: str, title: str, lines: list[str]) -> None:
        body.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="14" fill="#0b1230" '
                    f'stroke="{colour}" stroke-width="1.6"/>')
        body.append(_text(x + 18, y + 30, title, size=17, weight=700, fill=colour))
        for offset, line in enumerate(lines):
            body.append(_text(x + 18, y + 56 + 21 * offset, line, size=13, fill=DIM))

    def arrow(x1: int, y1: int, x2: int, y2: int, colour: str) -> None:
        body.append(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{colour}" stroke-width="2" class="flow"/>')
        body.append(f'<path d="M{x2} {y2} l-9 -5 v10 z" fill="{colour}"/>')

    box(40, 90, 210, 150, CYAN, "browser", ["React + TypeScript", "same origin only", "no CDN, no fonts,", "no analytics"])
    box(300, 90, 260, 150, VIOLET, "explorerlab", ["routes (a pure function)", "views per chain kind",
                                                    "search: shape, then node", "quorum: N nodes, 1 question"])
    box(610, 90, 260, 150, PINK, "chainlab", ["one endpoint policy", "one JSON-RPC client",
                                              "fallback + provenance", "hardened HTTP server"])
    arrow(250, 165, 298, 165, CYAN)
    arrow(560, 165, 608, 165, VIOLET)
    top, step = 56, 31
    for index, chain in enumerate(found):
        y = top + index * step
        body.append(f'<rect x="940" y="{y}" width="220" height="26" rx="8" fill="#0b1230" '
                    f'stroke="{chain.colour}" stroke-width="1.3"/>')
        body.append(f'<circle cx="958" cy="{y + 13}" r="5" fill="{chain.colour}"/>')
        body.append(_text(972, y + 17, chain.name, size=12, fill=INK))
        body.append(_text(1150, y + 17, chain.kind, size=10, fill=DIM, anchor="end"))
        body.append(f'<path d="M870 165 C905 165 905 {y + 13} 938 {y + 13}" fill="none" stroke="{chain.colour}" '
                    f'stroke-opacity="0.8" stroke-width="1.3" class="flow"/>')
    body.append(_text(1160, top + len(found) * step + 12, "yours: localhost unless you say otherwise",
                      size=12, fill=DIM, anchor="end"))
    # what never gets a socket
    body.append(f'<rect x="300" y="300" width="570" height="96" rx="14" fill="{RED}" fill-opacity="0.07" '
                f'stroke="{RED}" stroke-dasharray="5 5" class="deny"/>')
    body.append(_text(320, 330, "refused before a socket opens", size=16, weight=700, fill=RED))
    body.append(_text(320, 356, f"{explorers} explorer APIs · {hosted} hosted RPC providers · any other machine",
                      size=13, fill=INK))
    body.append(_text(320, 378, "eth_sendRawTransaction and every other write: not on the allowlist", size=13,
                      fill=DIM))
    body.append(f'<line x1="735" y1="240" x2="735" y2="298" stroke="{RED}" stroke-width="2" class="flow"/>')
    body.append(_text(745, 276, "✕", size=18, fill=RED, weight=700))
    return _svg(width, height, "architecture: browser, explorerlab, chainlab, your nodes", body, style)


COLUMNS = [("blocks", "blocks"), ("transactions", "transactions"), ("balance", "balance"),
           ("history", "address history"), ("events", "events"), ("quorum", "quorum"), ("names", "names")]


def capability_grid(found: list[Chain]) -> str:
    width = 1200
    row_height, top, left, first = 54, 110, 40, 200
    height = top + row_height * len(found) + 70
    column_width = (width - left - first - 40) // len(COLUMNS)
    style = (".row{animation:rise .9s ease-out both}"
             "@keyframes rise{from{opacity:0;transform:translateY(8px)}to{opacity:1;transform:none}}")
    colours = {"native": GREEN, "explained": "#fbbf24", "none": "#475569"}
    body = _backdrop(width, height, "g")
    body.append(_text(40, 46, "// what each chain's node can answer, and what the page shows", size=15, fill=CYAN))
    for index, (_, title) in enumerate(COLUMNS):
        body.append(_text(left + first + column_width * index + column_width / 2, 88, title, size=13,
                          fill=DIM, anchor="middle"))
    for row, chain in enumerate(found):
        y = top + row * row_height
        body.append(f'<g class="row" style="animation-delay:{row * 0.12:.2f}s">')
        body.append(f'<rect x="{left}" y="{y}" width="{width - 2 * left}" height="{row_height - 8}" rx="10" '
                    f'fill="#0b1230" stroke="{chain.colour}" stroke-opacity="0.35"/>')
        body.append(f'<circle cx="{left + 22}" cy="{y + 23}" r="7" fill="{chain.colour}"/>')
        body.append(_text(left + 40, y + 28, chain.name, size=15, weight=700, fill=INK))
        for index, (key, _) in enumerate(COLUMNS):
            text, state = cell(chain, key)
            x = left + first + column_width * index
            colour = colours[state]
            body.append(f'<rect x="{x + 6}" y="{y + 8}" width="{column_width - 12}" height="30" rx="8" '
                        f'fill="{colour}" fill-opacity="0.10" stroke="{colour}" stroke-opacity="0.6"/>')
            room = column_width - 24
            # A long method name is squeezed to its cell rather than spilling out of it.
            fit = f' textLength="{room}" lengthAdjust="spacingAndGlyphs"' if len(text) * 6.4 > room else ""
            body.append(_text(x + column_width / 2, y + 28, text, size=11, fill=colour, anchor="middle", extra=fit))
        body.append("</g>")
    legend_y = height - 30
    for index, (state, label) in enumerate([("native", "the node answers it"),
                                            ("explained", "the node keeps no index: the page says which call it would need"),
                                            ("none", "not a thing this chain has")]):
        x = 40 + [0, 220, 780][index]
        body.append(f'<rect x="{x}" y="{legend_y - 11}" width="14" height="14" rx="3" fill="{colours[state]}"/>')
        body.append(_text(x + 22, legend_y, label, size=12, fill=DIM))
    return _svg(width, height, "capabilities per chain", body, style)


def test_chart(counts: Counter[str], web: int) -> str:
    rows = sorted(counts.items(), key=lambda item: (-item[1], item[0])) + [("web/src/*.test.tsx (vitest)", web)]
    width, top, bar_left, row_height = 1200, 96, 330, 38
    height = top + row_height * len(rows) + 40
    biggest = max(count for _, count in rows)
    style = (".bar{transform-origin:left;animation:grow 1.2s cubic-bezier(.2,.8,.2,1) both}"
             "@keyframes grow{from{transform:scaleX(0)}to{transform:scaleX(1)}}")
    body = _backdrop(width, height, "t")
    total = sum(count for _, count in rows)
    body.append(_text(40, 46, f"// {total} tests: {sum(counts.values())} Python, {web} front end", size=15,
                      fill=CYAN))
    body.append(_text(40, 72, "collected by pytest and vitest when this figure was drawn", size=12, fill=DIM))
    for index, (name, count) in enumerate(rows):
        y = top + index * row_height
        length = (width - bar_left - 120) * count / biggest
        colour = PINK if name.startswith("web/") else (CYAN if "e2e" in name else VIOLET)
        body.append(_text(bar_left - 16, y + 19, name, size=13, fill=INK, anchor="end"))
        body.append(f'<rect class="bar" style="animation-delay:{index * 0.08:.2f}s" x="{bar_left}" y="{y + 4}" '
                    f'width="{length:.1f}" height="22" rx="6" fill="{colour}" fill-opacity="0.85"/>')
        body.append(_text(bar_left + length + 10, y + 20, str(count), size=13, fill=colour))
    return _svg(width, height, "test counts", body, style)


# -- the README block --------------------------------------------------------------
START, END = "<!-- figures:stats -->", "<!-- /figures:stats -->"


def stats_block(found: list[Chain], counts: Counter[str], web: int) -> str:
    explorers, hosted = refused()
    python_total = sum(counts.values())
    lines = [
        START,
        "| chains | hosts refused by name | keys held | Python tests | front-end tests |",
        "| :---: | :---: | :---: | :---: | :---: |",
        f"| **{len(found)}** | **{explorers + hosted}** ({explorers} explorers, {hosted} hosted RPC) | **0** "
        f"| **{python_total}** ({counts.get('test_e2e.py', 0)} end to end) | **{web}** |",
        END,
    ]
    return "\n".join(lines)


def render() -> dict[Path, str]:
    found = chains()
    counts = python_tests()
    web = web_tests()
    total = sum(counts.values()) + web
    files = {
        ASSETS / "banner.svg": banner(found, total),
        ASSETS / "architecture.svg": architecture(found),
        ASSETS / "chains.svg": capability_grid(found),
        ASSETS / "tests.svg": test_chart(counts, web),
    }
    readme = README.read_text(encoding="utf-8")
    pattern = re.compile(re.escape(START) + r".*?" + re.escape(END), re.DOTALL)
    if not pattern.search(readme):
        raise SystemExit(f"README.md has no {START} … {END} block")
    files[README] = pattern.sub(lambda _: stats_block(found, counts, web), readme)
    return files


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="exit 1 if a figure or the README is stale")
    args = parser.parse_args(argv)
    stale = []
    for path, content in render().items():
        current = path.read_text(encoding="utf-8") if path.exists() else None
        if current == content:
            continue
        stale.append(path.relative_to(ROOT).as_posix())
        if not args.check:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
    if args.check and stale:
        print("out of date: " + ", ".join(stale) + " (run python tools/figures.py)", file=sys.stderr)
        return 1
    print("rewrote: " + ", ".join(stale) if stale else "figures and README are current")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
