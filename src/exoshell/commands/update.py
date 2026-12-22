"""Bring the local setup up to date after upgrading ExOShell.

Upgrade the package first (`pipx upgrade exoshell` or `uv tool upgrade
exoshell`). Then this command repeats the steps an upgrade can leave stale:
pull the published sandbox image for this version, and refresh the imported
provider profiles. It asks before each step; --yes skips the questions.
It also warns when the local gateway configuration does not map your user onto
the image's `sandbox` account.
"""

from __future__ import annotations

import argparse
from collections.abc import Sequence

from exoshell import gateway_config
from exoshell.commands import image_pull, providers_sync
from exoshell.providers.ui import prompter_for


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="exoshell update", description=__doc__)
    parser.add_argument(
        "-y",
        "--yes",
        "--assume-yes",
        dest="yes",
        action="store_true",
        help="do each step without asking (provider diffs are still printed)",
    )
    parser.add_argument("--no-image", action="store_true", help="skip the image pull")
    parser.add_argument(
        "--no-verify",
        action="store_true",
        help="do not check who built the pulled image",
    )
    parser.add_argument(
        "--no-providers", action="store_true", help="skip the provider profile update"
    )
    return parser


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    return build_parser().parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    status = 0
    hint = gateway_config.userns_hint()
    if hint:
        print(f"warning: {hint}")
    if not args.no_image:
        if prompter_for(args.yes).confirm("pull the sandbox image"):
            result = image_pull.main(["--no-verify"] if args.no_verify else [])
            print("image: done" if result == 0 else f"image: failed (exit {result})")
            status = status or result
        else:
            print("image: skipped")
    if not args.no_providers:
        if prompter_for(args.yes).confirm("refresh imported provider profiles"):
            result = providers_sync.main(["--yes"] if args.yes else [])
            print(
                "providers: done"
                if result == 0
                else f"providers: failed (exit {result})"
            )
            status = status or result
        else:
            print("providers: skipped")
    return status
