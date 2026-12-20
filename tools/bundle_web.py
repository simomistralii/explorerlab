"""Copy the built front end into the package, so a wheel carries its own page.

    cd web && npm ci && npm run build && cd ..
    python tools/bundle_web.py
    python -m build

``pyproject.toml`` packages ``explorerlab/web/*``; this fills that directory
from ``web/dist`` (both are git-ignored build output). Without it a wheel
installs and `explorerlab serve` says there is no front end.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILT = ROOT / "web" / "dist"
PACKAGED = ROOT / "src" / "explorerlab" / "web"


def main() -> int:
    if not (BUILT / "index.html").is_file():
        print(f"error: no build at {BUILT}: run `npm ci && npm run build` in web/ first", file=sys.stderr)
        return 1
    if PACKAGED.exists():
        shutil.rmtree(PACKAGED)
    shutil.copytree(BUILT, PACKAGED)
    files = sorted(path.relative_to(PACKAGED).as_posix() for path in PACKAGED.rglob("*") if path.is_file())
    print(f"bundled {len(files)} files into {PACKAGED.relative_to(ROOT)}: {', '.join(files)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
