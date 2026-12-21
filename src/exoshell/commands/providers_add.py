"""Import provider profiles as needed and create provider instances.

Run on the gateway host (the `openshell` CLI is required, not inside the
sandbox):

  exoshell providers add                         # menu of profiles without an instance
  exoshell providers add exoshell-github-cli     # import if needed, create exoshell-github
  exoshell providers add exoshell-codex-cli --name work-codex
  exoshell providers add exoshell-github-cli -y  # no prompts; secrets from the environment

Credentials come from the environment variables named by the profile when set
(you are asked to confirm, or not asked with -y) and are otherwise read with
getpass. They reach `openshell` only through the subprocess environment.
Credential-free profiles are created without credentials; discovery-only
profiles use `--from-existing`.
"""

from __future__ import annotations

import argparse
import getpass
import sys
from collections.abc import Sequence
from pathlib import Path

from exoshell.providers import definitions, flows
from exoshell.providers.gateway import Gateway, GatewayError, OpenShellMissing
from exoshell.providers.ui import prompter_for


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="exoshell providers add",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "ids", nargs="*", help="profile IDs to add (default: choose from a menu)"
    )
    parser.add_argument(
        "--name",
        help="instance name (only with one profile ID; default derived from the ID)",
    )
    parser.add_argument(
        "-y",
        "--yes",
        "--assume-yes",
        dest="yes",
        action="store_true",
        help="answer yes to every confirmation and never prompt; secrets must be "
        "in the environment",
    )
    parser.add_argument(
        "--profile-dir",
        type=Path,
        default=None,
        help="directory of provider-profile YAML files (default: ExOShell data directories)",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.name and len(args.ids) != 1:
        parser.error("--name needs exactly one profile ID")
    if args.yes and not args.ids:
        parser.error("--yes needs profile IDs (nothing to choose from without a menu)")
    if not args.yes and not sys.stdin.isatty():
        print("error: run from a terminal or pass --yes", file=sys.stderr)
        return 1
    gateway = Gateway()
    ui = prompter_for(args.yes)
    try:
        if not gateway.available():
            print(
                "error: 'openshell' CLI not found; run this on the gateway host.",
                file=sys.stderr,
            )
            return 1
        defs = definitions.load_profiles(
            args.profile_dir, lambda m: print(f"warning: {m}", file=sys.stderr)
        )
        result = flows.add(
            gateway, ui, defs, args.ids, name=args.name, assume_yes=args.yes
        )
    except (EOFError, KeyboardInterrupt):
        print("\nInterrupted.", file=sys.stderr)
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
    except (definitions.DefinitionError, GatewayError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    print(result.summary("added"))
    return 0 if result.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
