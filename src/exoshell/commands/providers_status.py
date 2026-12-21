"""Show provider status and the command that fixes each problem.

Read-only: never prompts and never changes anything, so it works without a
terminal. Run on the gateway host (the `openshell` CLI is required):

  exoshell providers                  # imported profiles and their instances
  exoshell providers --all            # also profiles that are only available locally
  exoshell providers exoshell-github  # one profile or instance
  exoshell providers --json           # machine-readable (version 1)
  exoshell providers --check          # exit 1 when something needs attention
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from exoshell.commands import COMMANDS
from exoshell.providers import definitions, status
from exoshell.providers.gateway import Gateway, GatewayError, OpenShellMissing


def _subcommands() -> list[str]:
    return [
        c.name.split()[1]
        for c in COMMANDS
        if c.name.startswith("providers ") and c.name != "providers status"
    ]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="exoshell providers",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="subcommands: " + ", ".join(_subcommands()),
    )
    parser.add_argument(
        "ids", nargs="*", help="profile IDs or instance names to show (default: all)"
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="also show profiles that are not imported and custom ones",
    )
    parser.add_argument("--json", action="store_true", help="print JSON (version 1)")
    parser.add_argument(
        "--check",
        action="store_true",
        help="exit 1 if any profile is stale or any credential is missing",
    )
    parser.add_argument(
        "--profile-dir",
        type=Path,
        default=None,
        help="directory of provider-profile YAML files (default: ExOShell data directories)",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    gateway = Gateway()
    try:
        defs = definitions.load_profiles(
            args.profile_dir, lambda m: print(f"warning: {m}", file=sys.stderr)
        )
        current = status.build_status(
            gateway, defs, show_all=args.all, selection=args.ids
        )
        if args.ids:
            known = {p.id for p in current.profiles}
            names = {i.name for p in current.profiles for i in p.instances}
            unknown = [i for i in args.ids if i not in known and i not in names]
            if unknown:
                print(
                    f"exoshell providers: '{unknown[0]}' is not a subcommand, "
                    f"profile or instance; subcommands: {', '.join(_subcommands())}",
                    file=sys.stderr,
                )
                return 2
    except OpenShellMissing:
        print(
            "error: 'openshell' CLI not found; run this on the gateway host.",
            file=sys.stderr,
        )
        return 1
    except (definitions.DefinitionError, GatewayError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(current.to_json(), indent=2))
    else:
        print(status.render(current, hint_all=not (args.all or args.ids)))
    return 1 if args.check and current.next else 0


if __name__ == "__main__":
    raise SystemExit(main())
