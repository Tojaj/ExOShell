"""Refresh imported provider profiles from the ExOShell definitions.

Profile import is create-only, so updating means: export the live profile,
copy the definition's description, endpoints and binaries over it (keeping
deployment metadata such as resource_version), lint, and update. Profiles are
compared as data, so formatting differences never count as changes. The diff
is shown by default; prompts can be skipped with --yes.

Run on the gateway host (the `openshell` CLI is required, not inside the
sandbox):

  exoshell providers update                       # every imported profile
  exoshell providers update exoshell-github-cli   # selected profiles
  exoshell providers update --yes                 # no prompts, diffs still shown
  exoshell providers update --check               # report only; exit 1 if stale
"""

from __future__ import annotations

import argparse
import sys
import tempfile
from pathlib import Path
from typing import Any

from exoshell import state
from exoshell.providers import definitions, refresh, steps
from exoshell.providers.gateway import Gateway, GatewayError
from exoshell.providers.ui import Prompter, prompter_for


def apply_update(
    gateway: Gateway, ui: Prompter, profile_id: str, merged: dict[str, Any]
) -> bool:
    with tempfile.TemporaryDirectory(prefix="exoshell-profile-") as directory:
        path = Path(directory) / f"{profile_id}.yaml"
        path.write_text(refresh.dump(merged), encoding="utf-8")
        if not steps.lint_profile(gateway, ui, path):
            return False
        try:
            output = gateway.update_profile(profile_id, path)
        except GatewayError as error:
            if error.output:
                print(error.output, end="")
            print(f"error: {error}", file=sys.stderr)
            return False
    if output:
        print(output, end="")
    return True


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="exoshell providers update", description=__doc__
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


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    return build_parser().parse_args(argv)


def summary(
    updated: list[str],
    current: list[str],
    skipped: list[str],
    stale: list[str],
    failed: list[str],
) -> str:
    """One line of counts; names appear only for groups that need attention."""
    parts = [f"{len(current)} up to date"]
    for label, names in (
        ("out of date", stale),
        ("updated", updated),
        ("skipped", skipped),
        ("failed", failed),
    ):
        if names:
            parts.append(f"{len(names)} {label} ({', '.join(names)})")
    return "summary: " + ", ".join(parts)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    gateway = Gateway()
    if not gateway.available():
        print(
            "error: 'openshell' CLI not found; run this helper on the gateway host.",
            file=sys.stderr,
        )
        return 1
    try:
        defs = definitions.load_profiles(
            args.profile_dir, lambda m: print(f"warning: {m}", file=sys.stderr)
        )
        ids = args.ids or sorted(gateway.imported_profile_ids())
    except (definitions.DefinitionError, GatewayError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    if not ids:
        print("error: no imported profiles found; pass profile IDs", file=sys.stderr)
        return 1
    ui = prompter_for(args.yes)

    updated: list[str] = []
    skipped: list[str] = []
    current: list[str] = []
    stale: list[str] = []
    failed: list[str] = []
    for profile_id in ids:
        entry = defs.get(profile_id)
        if entry is None:
            print(f"skip: {profile_id} has no definition (custom profile?)")
            skipped.append(profile_id)
            continue
        try:
            live = gateway.export_profile(profile_id)
        except GatewayError as error:
            print(error.output, end="", file=sys.stderr)
            print(f"error: {error}", file=sys.stderr)
            failed.append(profile_id)
            continue
        try:
            merged = refresh.merge(live, entry.profile, str(entry.path))
        except ValueError as error:
            print(f"error: {error}", file=sys.stderr)
            failed.append(profile_id)
            continue
        if not refresh.differs(live, merged):
            print(f"up to date: {profile_id}")
            current.append(profile_id)
            continue
        print(f"--- {profile_id} ({entry.path})")
        print(refresh.unified_diff(live, merged), end="")
        for note in refresh.widening(live, merged):
            print(f"warning: widens access: {note}")
        stale.append(profile_id)
        if args.check:
            continue
        if not ui.confirm(f"update {profile_id}"):
            print(f"skip: {profile_id}")
            skipped.append(profile_id)
            continue
        if apply_update(gateway, ui, profile_id, merged):
            updated.append(profile_id)
        else:
            failed.append(profile_id)
    print(summary(updated, current, skipped, stale if args.check else [], failed))
    # A full run that leaves nothing out of date records the current version.
    complete = not (args.ids or failed or skipped)
    remaining = stale if args.check else []
    if complete and not remaining:
        state.record(state.PROFILES_KEY)
    if failed:
        return 1
    return 1 if args.check and stale else 0


if __name__ == "__main__":
    raise SystemExit(main())
