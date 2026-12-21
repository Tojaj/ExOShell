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
import copy
import difflib
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

import yaml

from exoshell import state
from exoshell.commands import providers_setup as setup

# Fields refreshed from the definition; everything else on the live profile is kept.
UPDATED_FIELDS = ("description", "endpoints", "binaries")


class _IndentDumper(yaml.SafeDumper):
    """Indent block sequences like the repository files, for stable output."""

    def increase_indent(self, flow: bool = False, indentless: bool = False) -> None:
        return super().increase_indent(flow, False)


def dump(profile: dict[str, Any]) -> str:
    return yaml.dump(
        profile,
        Dumper=_IndentDumper,
        sort_keys=False,
        default_flow_style=False,
        allow_unicode=True,
        width=4096,
    )


def merge(live: dict[str, Any], definition: dict[str, Any], source: str) -> dict:
    """Return the live profile with the refreshed fields taken from the definition."""
    merged = copy.deepcopy(live)
    for key in UPDATED_FIELDS:
        if key not in definition:
            raise ValueError(f"{source} has no '{key}' to copy")
        merged[key] = copy.deepcopy(definition[key])
    return merged


def _normalize(value: Any) -> Any:
    """Drop empty values so defaults the gateway adds do not look like changes."""
    if isinstance(value, dict):
        items = {k: _normalize(v) for k, v in value.items()}
        return {k: v for k, v in items.items() if v not in (None, "", [], {})}
    if isinstance(value, list):
        return [_normalize(item) for item in value]
    return value


def differs(live: dict[str, Any], merged: dict[str, Any]) -> bool:
    """Whether the refreshed fields differ in meaning (not just formatting)."""
    return any(
        _normalize(live.get(key)) != _normalize(merged.get(key))
        for key in UPDATED_FIELDS
    )


def _endpoint_keys(profile: dict[str, Any]) -> dict[tuple[Any, Any], Any]:
    return {
        (e.get("host"), e.get("port")): e.get("access")
        for e in profile.get("endpoints") or []
        if isinstance(e, dict)
    }


def widening(live: dict[str, Any], merged: dict[str, Any]) -> list[str]:
    """Describe changes that grant more network or binary access."""
    notes: list[str] = []
    before, after = _endpoint_keys(live), _endpoint_keys(merged)
    for (host, port), access in after.items():
        if (host, port) not in before:
            notes.append(f"new endpoint {host}:{port}")
        elif before[(host, port)] != access:
            notes.append(
                f"endpoint {host}:{port} access {before[(host, port)]!r} -> {access!r}"
            )
    for binary in merged.get("binaries") or []:
        if binary not in (live.get("binaries") or []):
            notes.append(f"new binary {binary}")
    return notes


def unified_diff(live: dict[str, Any], merged: dict[str, Any]) -> str:
    return "".join(
        difflib.unified_diff(
            dump(live).splitlines(keepends=True),
            dump(merged).splitlines(keepends=True),
            fromfile="live",
            tofile="definition",
        )
    )


def export_live(profile_id: str) -> dict[str, Any] | None:
    result = subprocess.run(  # noqa: S603
        ["openshell", "provider", "profile", "export", profile_id, "-o", "yaml"],  # noqa: S607
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        print(result.stderr or result.stdout, end="", file=sys.stderr)
        print(f"error: could not export {profile_id}", file=sys.stderr)
        return None
    loaded = yaml.safe_load(result.stdout)
    return loaded if isinstance(loaded, dict) else None


def apply_update(profile_id: str, merged: dict[str, Any]) -> bool:
    with tempfile.TemporaryDirectory(prefix="exoshell-profile-") as directory:
        path = Path(directory) / f"{profile_id}.yaml"
        path.write_text(dump(merged), encoding="utf-8")
        if not setup.run_lint(path):
            return False
        result = subprocess.run(  # noqa: S603
            ["openshell", "provider", "profile", "update", profile_id, "-f", str(path)],  # noqa: S607
            check=False,
        )
    if result.returncode != 0:
        print(f"error: update failed for {profile_id}", file=sys.stderr)
        return False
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
    setup.check_openshell()
    definitions = setup.load_profiles(args.profile_dir)
    ids = args.ids or sorted(setup.list_imported_profiles())
    if not ids:
        print("error: no imported profiles found; pass profile IDs", file=sys.stderr)
        return 1

    updated: list[str] = []
    skipped: list[str] = []
    current: list[str] = []
    stale: list[str] = []
    failed: list[str] = []
    for profile_id in ids:
        entry = definitions.get(profile_id)
        if entry is None:
            print(f"skip: {profile_id} has no definition (custom profile?)")
            skipped.append(profile_id)
            continue
        live = export_live(profile_id)
        if live is None:
            failed.append(profile_id)
            continue
        try:
            merged = merge(live, entry["profile"], str(entry["path"]))
        except ValueError as error:
            print(f"error: {error}", file=sys.stderr)
            failed.append(profile_id)
            continue
        if not differs(live, merged):
            print(f"up to date: {profile_id}")
            current.append(profile_id)
            continue
        print(f"--- {profile_id} ({entry['path']})")
        print(unified_diff(live, merged), end="")
        for note in widening(live, merged):
            print(f"warning: widens access: {note}")
        stale.append(profile_id)
        if args.check:
            continue
        if not setup.confirm(f"update {profile_id}", args.yes):
            print(f"skip: {profile_id}")
            skipped.append(profile_id)
            continue
        if apply_update(profile_id, merged):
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
