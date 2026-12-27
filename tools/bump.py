"""Prepare a release version in one commit: package, pyproject, CHANGELOG, figures.

    python tools/bump.py 0.3.0

The version is written in three places that have to agree, and the generated
figures draw it, so they have to be rewritten in the same commit. This script
does that in the working tree and leaves the commit to you:

  1. ``pyproject.toml``: ``version = "X.Y.Z"``
  2. ``src/<package>/__init__.py``: ``__version__ = "X.Y.Z"``
  3. ``CHANGELOG.md``: a new heading for X.Y.Z, in the style the file already
     uses, replacing an ``## Unreleased`` heading if there is one
  4. ``python tools/figures.py``: every generated figure and README block

It then runs ``python tools/figures.py --check`` and exits 1 if anything is still
stale, runs the test suite when pytest is installed (a test that hardcodes the old
version number fails there, which is the point), and checks that pyproject, the
package and the first CHANGELOG heading agree. It does not commit, tag or publish
anything.

Exit status: 0 when the tree is ready to commit, 1 when a check failed, 2 when the
arguments are wrong.
"""

from __future__ import annotations

import datetime
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HEADING = re.compile(r"^## \[?(\d+\.\d+\.\d+[^\s\]]*)\]?(?:\s*-\s*|\s*\()", re.M)
UNRELEASED = re.compile(r"^## Unreleased\s*$", re.M)


def fail(message: str) -> int:
    print(f"bump: {message}", file=sys.stderr)
    return 1


def package_dir() -> Path:
    candidates = sorted(path for path in (ROOT / "src").iterdir() if (path / "__init__.py").exists())
    if len(candidates) != 1:
        raise SystemExit(f"bump: expected one package under src/, found {[path.name for path in candidates]}")
    return candidates[0]


def rewrite(path: Path, pattern: str, replacement: str, what: str) -> bool:
    """Replace the one line matching pattern. Returns True when the file changed."""
    text = path.read_text(encoding="utf-8")
    new_text, count = re.subn(pattern, replacement, text, count=1, flags=re.M)
    if count != 1:
        raise SystemExit(f"bump: could not find {what} in {path.relative_to(ROOT)}")
    if new_text == text:
        return False
    path.write_text(new_text, encoding="utf-8")
    return True


def update_changelog(version: str, date: str) -> bool:
    """Add the heading for version, or replace ## Unreleased with it."""
    path = ROOT / "CHANGELOG.md"
    text = path.read_text(encoding="utf-8")
    if re.search(rf"^## \[?{re.escape(version)}\]?(?:\s*-\s*|\s*\()", text, re.M):
        return False
    match = HEADING.search(text)
    if match is None:
        raise SystemExit("bump: no version heading in CHANGELOG.md to copy the style from")
    bracketed = text[match.start() : match.start() + 4] == "## ["
    heading = f"## [{version}] - {date}" if bracketed else f"## {version} ({date})"
    unreleased = UNRELEASED.search(text)
    if unreleased is not None:
        text = text[: unreleased.start()] + heading + text[unreleased.end() :]
    else:
        text = text[: match.start()] + heading + "\n\n" + text[match.start() :]
    path.write_text(text, encoding="utf-8")
    return True


def run(args: list[str]) -> int:
    return subprocess.run([sys.executable, *args], cwd=ROOT, check=False).returncode


def first_heading() -> str:
    match = HEADING.search((ROOT / "CHANGELOG.md").read_text(encoding="utf-8"))
    if match is None:
        raise SystemExit("bump: CHANGELOG.md has no version heading")
    return match.group(1)


def declared_version() -> str:
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    match = re.search(r'^version = "([^"]+)"', text, re.M)
    if match is None:
        raise SystemExit("bump: pyproject.toml has no version")
    return match.group(1)


def package_version(package: Path) -> str:
    text = (package / "__init__.py").read_text(encoding="utf-8")
    match = re.search(r'^__version__ = "([^"]+)"', text, re.M)
    if match is None:
        raise SystemExit(f"bump: {package.name}/__init__.py has no __version__")
    return match.group(1)


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print("usage: python tools/bump.py X.Y.Z", file=sys.stderr)
        return 2
    version = argv[0]
    if re.fullmatch(r"\d+\.\d+\.\d+", version) is None:
        print(f"bump: {version!r} is not X.Y.Z", file=sys.stderr)
        return 2
    package = package_dir()
    pyproject_changed = rewrite(
        ROOT / "pyproject.toml", r'^version = "[^"]+"', f'version = "{version}"', "the project version"
    )
    package_changed = rewrite(
        package / "__init__.py", r'^__version__ = "[^"]+"', f'__version__ = "{version}"', "__version__"
    )
    changelog_changed = update_changelog(version, datetime.date.today().isoformat())
    changed = [
        name
        for name, edited in (
            ("pyproject.toml", pyproject_changed),
            (f"src/{package.name}/__init__.py", package_changed),
            ("CHANGELOG.md", changelog_changed),
        )
        if edited
    ]
    if run(["tools/figures.py"]) != 0:
        return fail("tools/figures.py failed; the figures were not regenerated")
    if run(["tools/figures.py", "--check"]) != 0:
        return fail("tools/figures.py --check still reports stale output; the tree is not ready to commit")
    if run(["-c", "import pytest"]) == 0:
        if run(["-m", "pytest", "-q"]) != 0:
            return fail("the test suite fails at this version; fix it before you commit")
    else:
        print("bump: pytest is not installed here, so the tests were not run: run them before you commit")
    declared, package_found, heading = declared_version(), package_version(package), first_heading()
    if (declared, package_found, heading) != (version, version, version):
        return fail(f"pyproject, package and CHANGELOG disagree: {declared}, {package_found}, {heading}")
    print(f"bump: {package.name} {version} is ready to commit")
    print("bump: edited " + (", ".join(changed) if changed else "nothing (already at this version)"))
    print("bump: the figures are current; commit and tag it, then publish the release")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
