#!/usr/bin/env python3
"""Install a built wheel in a clean virtual environment and exercise it.

  scripts/smoke-test-wheel.py dist/exoshell-*.whl

Runs from outside the checkout so only the installed package is used, and checks
that the command works and that the bundled data resolves from the package.
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

CHECK = """
from exoshell import paths

assert not paths.is_source_checkout(), paths.BUNDLED_ROOT
assert paths.find_resource("policies", "policy.yaml")
assert paths.find_resource("policy-overlays", "github-push.yaml")
assert len(paths.list_resources("provider-profiles")) > 10
assert (paths.find_dir("sandboxes", "local-user") / "Dockerfile").is_file()
"""


def run(command: list[str], **options: object) -> None:
    subprocess.run(command, check=True, **options)  # type: ignore[call-overload]  # noqa: S603


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__, file=sys.stderr)
        return 2
    wheel = Path(argv[0]).resolve()
    with tempfile.TemporaryDirectory(prefix="exoshell-smoke-") as directory:
        work = Path(directory)
        venv = work / "venv"
        run([sys.executable, "-m", "venv", str(venv)])
        run([str(venv / "bin/pip"), "install", "--no-cache-dir", str(wheel)])
        run([str(venv / "bin/exoshell"), "--help"], cwd=work, stdout=subprocess.DEVNULL)
        run([str(venv / "bin/python"), "-I", "-c", CHECK], cwd=work)
    print("ok: wheel installs and bundled data resolves")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
