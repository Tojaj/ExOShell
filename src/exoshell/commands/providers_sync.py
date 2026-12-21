"""Bring imported provider profiles up to date with the ExOShell definitions.

Profile import is create-only, so syncing means: export the live profile, copy
the definition's description, endpoints and binaries over it (keeping
deployment metadata such as resource_version), lint, and update. Profiles are
compared as data, so formatting differences never count as changes. The diff is
shown by default; prompts can be skipped with --yes. Never imports profiles or
creates instances (see `exoshell providers add`). Credentials that can be
refreshed without a browser (the Atlassian OAuth access token) are refreshed
too; an instance without usable authorization is reported as needing
`exoshell providers rotate NAME`.

Run on the gateway host (the `openshell` CLI is required, not inside the
sandbox):

  exoshell providers sync                       # every imported profile
  exoshell providers sync exoshell-github-cli   # selected profiles
  exoshell providers sync --yes                 # no prompts, diffs still shown
  exoshell providers sync --check               # report only; exit 1 if stale
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from exoshell import state
from exoshell.providers import definitions, flows
from exoshell.providers.gateway import Gateway, GatewayError, OpenShellMissing
from exoshell.providers.ui import prompter_for


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="exoshell providers sync",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("ids", nargs="*", help="profile IDs (default: all imported)")
    parser.add_argument(
        "--profile-dir",
        type=Path,
        default=None,
        help="directory of provider-profile YAML files (default: ExOShell data directories)",
    )
    parser.add_argument(
        "-y",
        "--yes",
        "--assume-yes",
        dest="yes",
        action="store_true",
        help="apply changes without prompting; diffs are still printed",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="show differences only; exit 1 if any profile is out of date",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    gateway = Gateway()
    try:
        if not gateway.available():
            raise OpenShellMissing("")
        defs = definitions.load_profiles(
            args.profile_dir, lambda m: print(f"warning: {m}", file=sys.stderr)
        )
        ids = args.ids or sorted(gateway.imported_profile_ids())
        if not ids:
            print(
                "error: no imported profiles found; pass profile IDs", file=sys.stderr
            )
            return 1
        result = flows.sync(
            gateway,
            prompter_for(args.yes),
            defs,
            ids,
            check=args.check,
            credential_types=set(args.ids) if args.ids else None,
        )
    except OpenShellMissing:
        print(
            "error: 'openshell' CLI not found; run this on the gateway host.",
            file=sys.stderr,
        )
        return 1
    except (definitions.DefinitionError, GatewayError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    print(result.summary())
    # A full run that leaves nothing out of date records the current version.
    if not args.ids and result.complete:
        state.record(state.PROFILES_KEY)
    if not result.ok:
        return 1
    return 1 if args.check and result.attention else 0


if __name__ == "__main__":
    raise SystemExit(main())
