"""Interactively import provider profiles and create provider instances.

Unified onboarding helper covering:
  a) importing provider profiles from a directory (default: provider-profiles/),
  b) creating provider instances from already-imported profiles,
  a+b) both in one run (the default).

Run on the gateway host (the `openshell` CLI is required, not inside the
sandbox):

  exoshell providers setup
  exoshell providers setup --only-import
  exoshell providers setup --only-create
  exoshell providers setup --profile-dir path/to/profiles exoshell-codex-cli
  exoshell providers setup --yes   # non-interactive: import all missing,
                                   # create default instances where absent

The interaction mirrors `exoshell providers rotate`: numbered menus,
Enter to finish, per-item [y/N] confirmation. Secrets are read with getpass
and passed to `openshell` through the subprocess environment only.

Create-command selection per profile (agreed in design review):
  * no `credentials:` block and no `discovery:` section -> plain
    `provider create --name ... --type ...` (credential-free registries);
  * `credentials:` block present -> prompt each credential and pass
    `--credential ENV_VAR` flags (get-started.md codex/claude pattern);
  * no `credentials:` block but a `discovery:` section present ->
    `--from-existing` with prompted values (custom discovery-only profiles).

This module is structured with cmd_import()/cmd_create() subcommand-ready
helpers so the future rotation/update-profile merge can move in without a
rewrite; `exoshell providers update` shares its helpers.
"""

from __future__ import annotations

import argparse
import getpass
import os
import sys
from pathlib import Path
from typing import NoReturn

from exoshell.providers import definitions, steps
from exoshell.providers.gateway import Gateway, GatewayError, Instance, OpenShellMissing
from exoshell.providers.ui import Prompter, prompter_for


def die(message: str, code: int = 1) -> NoReturn:
    print(f"error: {message}", file=sys.stderr)
    raise SystemExit(code)


def _warn(message: str) -> None:
    print(f"warning: {message}", file=sys.stderr)


def cmd_import(
    gateway: Gateway,
    ui: Prompter,
    profiles: dict[str, definitions.Definition],
    imported: set[str],
    wanted: list[str],
    auto_yes: bool,
) -> tuple[int, set[str]]:
    """Import profiles; returns (failures, updated imported set)."""
    ordered = [pid for pid in sorted(profiles) if not wanted or pid in wanted]
    if not ordered:
        print("No profiles match the selection.")
        return 0, imported
    failures = 0
    imported_now = 0
    skipped = 0

    if auto_yes:
        targets = [pid for pid in ordered if pid not in imported]
        if not targets:
            print("All selected profiles are already imported.")
            return 0, imported
        for pid in targets:
            path = profiles[pid].path
            print(f"--- {pid} ({path.name})")
            if not steps.lint_profile(gateway, ui, path) or not steps.import_profile(
                gateway, ui, pid, path
            ):
                failures += 1
                continue
            imported.add(pid)
            imported_now += 1
        print(f"imported: {imported_now}; failed: {failures}")
        return failures, imported

    while True:
        print("\nProvider profiles")
        for index, pid in enumerate(ordered, 1):
            status = "already imported" if pid in imported else "not imported"
            print(f"  {index:>2}  {pid} [{status}] ({profiles[pid].path.name})")
        if all(pid in imported for pid in ordered):
            print("All selected profiles are already imported.")
            break
        choice = ui.text("Select a profile to import (Enter to finish): ")
        if not choice:
            break
        try:
            selected = ordered[int(choice) - 1]
        except (ValueError, IndexError):
            print("Choose a numbered profile.")
            continue
        if selected in imported:
            print(f"note: {selected} is already imported (skipping)")
            skipped += 1
            continue
        path = profiles[selected].path
        print(f"--- {selected} ({path})")
        if not steps.lint_profile(gateway, ui, path):
            failures += 1
            continue
        if not ui.confirm(f"Import {selected} from {path.name}"):
            print(f"Skipped {selected}.")
            skipped += 1
            continue
        if steps.import_profile(gateway, ui, selected, path):
            imported.add(selected)
            imported_now += 1
        else:
            # import_profile already reports already-imported; treat as skip.
            if selected in gateway.imported_profile_ids():
                imported.add(selected)
                skipped += 1
            else:
                failures += 1
    print(f"imported: {imported_now}; skipped: {skipped}; failed: {failures}")
    return failures, imported


def run_create(
    gateway: Gateway,
    name: str,
    profile_id: str,
    replacements: dict[str, str],
    use_from_existing: bool,
) -> bool:
    try:
        gateway.create(name, profile_id, replacements, from_existing=use_from_existing)
    except GatewayError as error:
        print(error, file=sys.stderr)
        return False
    print(f"Created provider {name} (type {profile_id}).")
    return True


def _group_by_type(instances: list[Instance]) -> dict[str, list[str]]:
    grouped: dict[str, list[str]] = {}
    for instance in instances:
        grouped.setdefault(instance.type, []).append(instance.name)
    for names in grouped.values():
        names.sort()
    return grouped


def collect_credentials_interactive(
    ui: Prompter, slots: list[definitions.Slot]
) -> dict[str, str]:
    """Prompt once per slot; map the value onto every alias env var."""
    replacements: dict[str, str] = {}
    for description, env_vars in slots:
        value = ui.secret(f"{description} [{env_vars[0]}]")
        if value.strip():
            for env_var in env_vars:
                replacements[env_var] = value
    return replacements


def cmd_create(
    gateway: Gateway,
    ui: Prompter,
    profiles: dict[str, definitions.Definition],
    imported: set[str],
    wanted: list[str],
    auto_yes: bool,
) -> int:
    """Create provider instances from imported profiles; returns failure count."""
    try:
        providers = gateway.instances()
    except GatewayError as error:
        die(f"OpenShell provider list failed: {error}")
    grouped = _group_by_type(providers)
    taken = {p.name for p in providers}

    eligible = [pid for pid in sorted(imported) if pid in profiles]
    if wanted:
        eligible = [pid for pid in eligible if pid in wanted]
    if not eligible:
        if wanted:
            print("No imported profiles match the selection; import them first.")
        else:
            print("No imported profiles with local definitions; import them first.")
        return 0

    failures = 0
    created = 0

    if auto_yes:
        for pid in eligible:
            profile = profiles[pid].profile
            existing = grouped.get(pid, [])
            if existing:
                print(
                    f"skip: {pid} already has instance(s): {', '.join(existing)} (--yes)"
                )
                continue
            name = definitions.default_instance_name(pid, taken)
            slots = definitions.credential_slots(profile)
            use_from_existing = False
            if not slots and definitions.discovery_slots(profile):
                use_from_existing = True
                slots = definitions.discovery_slots(profile)
            replacements = {
                k: v
                for k, v in os.environ.items()
                if k in {e for _, es in slots for e in es} and v.strip()
            }
            required_missing = [
                envs[0]
                for desc, envs in slots
                if profile.get("credentials")
                and not any(replacements.get(e, "").strip() for e in envs)
                and definitions.is_required(profile, desc)
            ]
            if slots and not replacements and definitions.credential_slots(profile):
                print(f"skip: {pid} needs credentials in the environment for --yes")
                failures += 1
                continue
            if required_missing:
                print(
                    f"skip: {pid} missing required credentials: {', '.join(required_missing)}"
                )
                failures += 1
                continue
            print(f"--- {pid} -> {name}")
            if run_create(gateway, name, pid, replacements, use_from_existing):
                created += 1
                taken.add(name)
            else:
                failures += 1
        print(f"created: {created}; failed: {failures}")
        return failures

    while True:
        try:
            providers = gateway.instances()
        except GatewayError as error:
            print(f"warning: provider refresh failed: {error}", file=sys.stderr)
            providers = []
        grouped = _group_by_type(providers)
        taken = {p.name for p in providers}
        print("\nImported profiles (create instances)")
        for index, pid in enumerate(eligible, 1):
            existing = grouped.get(pid, [])
            status = f"instances: {', '.join(existing)}" if existing else "no instances"
            print(f"  {index:>2}  {pid} [{status}]")
        choice = ui.text(
            "Select a profile to create a provider from (Enter to finish): "
        )
        if not choice:
            break
        try:
            pid = eligible[int(choice) - 1]
        except (ValueError, IndexError):
            print("Choose a numbered profile.")
            continue
        profile = profiles[pid].profile
        existing = grouped.get(pid, [])
        suggestion = definitions.default_instance_name(pid, taken)
        if existing:
            print(f"Existing instance(s) for {pid}: {', '.join(existing)}")
        name = ui.text(f"Instance name [{suggestion}]: ") or suggestion
        if not name:
            print("Instance name cannot be empty.")
            continue
        if name in taken:
            print(f"A provider named {name} already exists; choose another name.")
            continue
        slots = definitions.credential_slots(profile)
        use_from_existing = False
        if not slots:
            disco = definitions.discovery_slots(profile)
            if disco:
                use_from_existing = True
                slots = disco
                print(
                    "No credentials block; using --from-existing with prompted values."
                )
            else:
                print("Credential-free profile; creating without credentials.")
        replacements = {}
        if slots:
            try:
                replacements = collect_credentials_interactive(ui, slots)
            except (EOFError, KeyboardInterrupt):
                print("\nCreation interrupted.")
                return failures
            except getpass.GetPassWarning:
                print(
                    "Unable to disable terminal echo. "
                    "Run this helper from an interactive terminal.",
                    file=sys.stderr,
                )
                failures += 1
                continue
            if not replacements:
                print("No values entered.")
                if use_from_existing or not definitions.credential_slots(profile):
                    pass
                elif not ui.confirm(f"Create {name} without credentials"):
                    print(f"Skipped {name}.")
                    continue
        credential_args = sorted(replacements)
        if slots and definitions.credential_slots(profile):
            missing = [
                envs[0]
                for desc, envs in definitions.credential_slots(profile)
                if not any(replacements.get(e, "").strip() for e in envs)
                and definitions.is_required(profile, desc)
            ]
            if missing:
                print(f"Missing required credentials: {', '.join(missing)}")
                if not ui.confirm(f"Create {name} anyway"):
                    print(f"Skipped {name}.")
                    continue
        if use_from_existing:
            detail = "--from-existing"
        elif credential_args:
            detail = f"--credential {', '.join(credential_args)}"
        else:
            detail = "no credentials"
        if not ui.confirm(f"Create provider {name} from {pid} ({detail})"):
            print(f"Skipped {name}.")
            continue
        if run_create(gateway, name, pid, replacements, use_from_existing):
            created += 1
        else:
            failures += 1
    print(f"created: {created}; failed: {failures}")
    return failures


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="exoshell providers setup", description=__doc__
    )
    parser.add_argument(
        "--profile-dir",
        type=Path,
        default=None,
        help="directory of provider-profile YAML files (default: provider-profiles/ in the ExOShell data directories)",
    )
    parser.add_argument(
        "ids",
        nargs="*",
        help="optional profile IDs to limit import/create (default: all)",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--only-import",
        action="store_true",
        help="only import profiles, skip provider creation",
    )
    mode.add_argument(
        "--only-create",
        action="store_true",
        help="only create providers, skip profile import",
    )
    parser.add_argument(
        "--yes",
        "-y",
        action="store_true",
        help="skip confirmation prompts (non-interactive)",
    )
    return parser


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    return build_parser().parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    gateway = Gateway()
    if not gateway.available():
        die("'openshell' CLI not found; run this helper on the gateway host.")
    profile_dir = args.profile_dir
    if not sys.stdin.isatty() and not args.yes:
        print(
            "Run this helper from an interactive terminal, or pass --yes.",
            file=sys.stderr,
        )
        return 1
    try:
        profiles = definitions.load_profiles(profile_dir, _warn)
    except definitions.DefinitionError as error:
        die(str(error))
    if not profiles:
        print(
            f"No provider profiles found in {profile_dir or 'the ExOShell data directories'}."
        )
        return 0
    unknown = [pid for pid in args.ids if pid not in profiles]
    if unknown:
        print(
            f"warning: no local definition for: {', '.join(unknown)}",
            file=sys.stderr,
        )
    wanted = [pid for pid in args.ids if pid in profiles]
    ui = prompter_for(args.yes)
    try:
        imported = gateway.imported_profile_ids()
    except GatewayError as error:
        print(f"OpenShell provider profile list failed: {error}", file=sys.stderr)
        return 1

    status = 0
    do_import = not args.only_create
    do_create = not args.only_import
    try:
        if do_import:
            failures, imported = cmd_import(
                gateway, ui, profiles, imported, wanted, args.yes
            )
            status += failures
        if do_create:
            # Refresh: imports above may have added profiles.
            try:
                imported = gateway.imported_profile_ids()
            except GatewayError as error:
                print(f"warning: profile refresh failed: {error}", file=sys.stderr)
            status += cmd_create(gateway, ui, profiles, imported, wanted, args.yes)
    except OpenShellMissing:
        print(
            "OpenShell CLI not found. Run this helper on the gateway host.",
            file=sys.stderr,
        )
        return 1
    except GatewayError as error:
        print(f"Setup failed: {error}", file=sys.stderr)
        return 1
    return 1 if status else 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (EOFError, KeyboardInterrupt):
        raise SystemExit("\nInterrupted.")
