#!/usr/bin/env python3
"""Check that a release tag matches the package version.

  scripts/check-release-version.py v1.2.3

Exits 0 when the tag is `v` plus the version in src/exoshell/__init__.py and the
version is a final release (no dev, pre-release, or local part); otherwise it
prints why and exits 1. Used by the release workflow and the release checklist.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

INIT = Path(__file__).resolve().parents[1] / "src" / "exoshell" / "__init__.py"
FINAL = re.compile(r"\d+\.\d+\.\d+")


def package_version(init: Path = INIT) -> str:
    match = re.search(
        r'^__version__ = "([^"]+)"$', init.read_text("utf-8"), re.MULTILINE
    )
    if match is None:
        raise ValueError(f"no __version__ in {init}")
    return match.group(1)


def check(tag: str, version: str) -> str | None:
    """Return a problem description, or None when the tag is releasable."""
    if not FINAL.fullmatch(version):
        return f"package version {version!r} is not a final X.Y.Z release"
    if tag != f"v{version}":
        return f"tag {tag!r} does not match package version {version!r} (expected v{version})"
    return None


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        problem = check(argv[0], package_version())
    except (OSError, ValueError) as error:
        problem = str(error)
    if problem:
        print(f"error: {problem}", file=sys.stderr)
        return 1
    print(f"ok: {argv[0]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
