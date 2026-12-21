"""Replace stored credentials of existing provider instances.

Run on the gateway host (the `openshell` CLI is required, not inside the
sandbox):

  exoshell providers rotate                    # menu of instances with stored credentials
  exoshell providers rotate exoshell-github    # one or more instances by name
  exoshell providers rotate exoshell-github -y # no prompts; values from the environment

Each stored credential is read from the environment variable the profile names
(you confirm it) or prompted without echo; press Enter to skip one. Instances
of profiles ExOShell does not define are rotated by their stored key names.
Values reach `openshell` only through the subprocess environment. Slots with no
new value are left unchanged. With -y, an instance with no value in the
environment fails and the run continues.
"""

from __future__ import annotations

import argparse
import getpass
import sys
from collections.abc import Sequence

from exoshell.providers import definitions, flows
from exoshell.providers.gateway import Gateway, GatewayError, OpenShellMissing
from exoshell.providers.ui import prompter_for


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="exoshell providers rotate",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "names",
        nargs="*",
        metavar="INSTANCE",
        help="provider instance names (default: choose from a menu)",
    )
    parser.add_argument(
        "-y",
        "--yes",
        "--assume-yes",
        dest="yes",
        action="store_true",
        help="answer yes to every confirmation and never prompt; new values must "
        "be in the environment",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.yes and not args.names:
        parser.error("--yes needs provider instance names")
    if not args.yes and not sys.stdin.isatty():
        print("error: run from a terminal or pass --yes", file=sys.stderr)
        return 1
    gateway = Gateway()
    try:
        if not gateway.available():
            raise OpenShellMissing("")
        defs = definitions.load_profiles(
            None, lambda m: print(f"warning: {m}", file=sys.stderr)
        )
        result = flows.rotate(
            gateway, prompter_for(args.yes), defs, args.names, assume_yes=args.yes
        )
    except (EOFError, KeyboardInterrupt):
        print("\nRotation interrupted.", file=sys.stderr)
        return 1
    except getpass.GetPassWarning:
        print(
            "error: unable to disable terminal echo; run from an interactive terminal",
            file=sys.stderr,
        )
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
    print(result.summary("rotated"))
    return 0 if result.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
