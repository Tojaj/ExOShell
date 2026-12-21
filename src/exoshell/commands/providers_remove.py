"""Delete provider instances, revoking their authorization where one is stored.

Run on the gateway host (the `openshell` CLI is required, not inside the
sandbox):

  exoshell providers remove exoshell-atlassian-mcp
  exoshell providers remove work-forge mail -y   # no prompts

For the Atlassian OAuth instance the refresh token is revoked and the local
authorization state is cleared. If revoking fails the local state is cleared
only when you confirm it at the prompt; with -y it is kept. Provider profiles
are never deleted (see `exoshell uninstall` or `openshell provider profile
delete`).
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from exoshell.providers import flows
from exoshell.providers.gateway import Gateway, GatewayError, OpenShellMissing
from exoshell.providers.ui import prompter_for


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="exoshell providers remove",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "names", nargs="+", metavar="INSTANCE", help="provider instance names"
    )
    parser.add_argument(
        "-y",
        "--yes",
        "--assume-yes",
        dest="yes",
        action="store_true",
        help="answer yes to every confirmation and never prompt",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if not args.yes and not sys.stdin.isatty():
        print("error: run from a terminal or pass --yes", file=sys.stderr)
        return 1
    gateway = Gateway()
    try:
        if not gateway.available():
            raise OpenShellMissing("")
        result = flows.remove(gateway, prompter_for(args.yes), args.names)
    except (EOFError, KeyboardInterrupt):
        print("\nInterrupted.", file=sys.stderr)
        return 1
    except OpenShellMissing:
        print(
            "error: 'openshell' CLI not found; run this on the gateway host.",
            file=sys.stderr,
        )
        return 1
    except GatewayError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    print(result.summary("removed"))
    return 0 if result.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
