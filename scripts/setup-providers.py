#!/usr/bin/env python3
"""Interactively import provider profiles and create provider instances.

Unified onboarding helper covering:
  a) importing provider profiles from a directory (default: provider-profiles/),
  b) creating provider instances from already-imported profiles,
  a+b) both in one run (the default).

Run on the gateway host, from the repository root (the `openshell` CLI and
python3 with PyYAML are required — not inside the sandbox):

  ./scripts/setup-providers.py
  ./scripts/setup-providers.py --only-import
  ./scripts/setup-providers.py --only-create
  ./scripts/setup-providers.py --profile-dir path/to/profiles exoshell-codex-cli
  ./scripts/setup-providers.py --yes   # non-interactive: import all missing,
                                       # create default instances where absent

The interaction mirrors scripts/rotate-provider-secrets.py: numbered menus,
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
rewrite; rotate-provider-secrets.py and update-provider-profiles.sh are
left untouched for now.
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import subprocess
import sys
import warnings
from pathlib import Path
from typing import NoReturn

_SRC = Path(__file__).resolve().parents[1] / "src"
if _SRC.is_dir():
    sys.path.insert(0, str(_SRC))
from exoshell import paths as exoshell_paths


def die(message: str, code: int = 1) -> NoReturn:
    print(f"error: {message}", file=sys.stderr)
    raise SystemExit(code)


def check_openshell() -> None:
    try:
        subprocess.run(
            ["openshell", "--help"],  # noqa: S607
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    except FileNotFoundError:
        die("'openshell' CLI not found; run this helper on the gateway host.")


def load_profiles(profile_dir: Path | None = None) -> dict[str, dict]:
    """Load *.yaml profiles keyed by profile id.

    An explicit directory is used alone. Otherwise profiles come from the
    ExOShell data directories, where user files shadow system files of the
    same name (ADR-0059).

    Returns {profile_id: {"path": Path, "profile": dict}}.
    """
    import yaml

    if profile_dir is None:
        paths = list(exoshell_paths.list_resources("provider-profiles").values())
    else:
        if not profile_dir.is_dir():
            die(f"profile directory not found: {profile_dir}")
        paths = sorted(profile_dir.glob("*.yaml"))
    profiles: dict[str, dict] = {}
    for path in paths:
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
        except Exception as error:  # noqa: BLE001
            print(f"warning: skipping {path.name}: {error}", file=sys.stderr)
            continue
        if not isinstance(data, dict) or not isinstance(data.get("id"), str):
            print(
                f"warning: skipping {path.name}: missing string 'id'", file=sys.stderr
            )
            continue
        pid = data["id"]
        if pid in profiles:
            print(
                f"warning: duplicate id {pid}: "
                f"{profiles[pid]['path'].name} and {path.name}; using first",
                file=sys.stderr,
            )
            continue
        profiles[pid] = {"path": path, "profile": data}
    return profiles


def list_imported_profiles() -> set[str]:
    """Return the set of imported provider-profile IDs.

    Prefers `provider profile list -o json`; falls back to the text-table
    parsing used by scripts/update-provider-profiles.sh.
    """
    # JSON attempt first.
    result = subprocess.run(
        ["openshell", "provider", "profile", "list", "-o", "json"],  # noqa: S607
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode == 0:
        try:
            payload = json.loads(result.stdout)
        except json.JSONDecodeError:
            pass
        else:
            items: list = []
            if isinstance(payload, dict):
                for key in ("profiles", "items", "data"):
                    if isinstance(payload.get(key), list):
                        items = payload[key]
                        break
                else:
                    # Some CLIs return {"<id>": {...}} mappings.
                    items = list(payload.values())
            elif isinstance(payload, list):
                items = payload
            ids: set[str] = set()
            for entry in items:
                if isinstance(entry, str):
                    ids.add(entry)
                elif isinstance(entry, dict):
                    for key in ("id", "name", "profile_id"):
                        if isinstance(entry.get(key), str):
                            ids.add(entry[key])
                            break
            return ids
    # Text-table fallback: first column after the header line.
    result = subprocess.run(
        ["openshell", "provider", "profile", "list"],  # noqa: S607
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        die(f"OpenShell provider profile list failed (exit {result.returncode}).")
    ids = set()
    lines = result.stdout.splitlines()
    for line in lines[1:]:
        parts = line.split()
        if parts:
            ids.add(parts[0])
    return ids


def list_providers() -> list[dict]:
    """List provider instances (paginated), mirroring rotate-provider-secrets.py."""
    providers = []
    command = ["openshell", "provider", "list", "-o", "json"]
    next_page = command
    seen_tokens = set()
    while True:
        # The page token is an argument to the OpenShell provider list command.
        result = subprocess.run(  # noqa: S603
            next_page, check=True, stdout=subprocess.PIPE, text=True
        )
        page = json.loads(result.stdout)
        if (
            not isinstance(page, dict)
            or not isinstance(page.get("providers"), list)
            or not isinstance(page.get("next_page_token"), str)
        ):
            raise TypeError("unexpected response from OpenShell provider list")
        for provider in page["providers"]:
            if not all(isinstance(provider.get(key), str) for key in ("name", "type")):
                raise TypeError("unexpected provider entry from OpenShell")
            providers.append(provider)
        token = page["next_page_token"]
        if not token:
            return providers
        if token in seen_tokens:
            raise ValueError("repeated page token from OpenShell provider list")
        seen_tokens.add(token)
        next_page = [*command, "--page-token", token]


def group_instances_by_type(providers: list[dict]) -> dict[str, list[str]]:
    grouped: dict[str, list[str]] = {}
    for provider in providers:
        grouped.setdefault(provider["type"], []).append(provider["name"])
    for names in grouped.values():
        names.sort()
    return grouped


def all_instance_names(providers: list[dict]) -> set[str]:
    return {p["name"] for p in providers}


def default_instance_name(profile_id: str, taken: set[str]) -> str:
    """Propose an instance name for a profile.

    Strips a trailing `-cli` (exoshell-codex-cli -> exoshell-codex, matching
    docs/get-started.md); `-ro` profiles keep their full id. Appends -2, -3,
    ... while the candidate is taken so repeated instances stay unique.
    """
    base = profile_id
    base = base.removesuffix("-cli")
    candidate = base
    suffix = 2
    while candidate in taken:
        candidate = f"{base}-{suffix}"
        suffix += 1
    return candidate


def credential_slots(profile: dict) -> list[tuple[str, list[str]]]:
    """Return [(description, [env_vars])] from a profile's credentials block."""
    slots: list[tuple[str, list[str]]] = []
    for credential in profile.get("credentials") or []:
        if not isinstance(credential, dict):
            continue
        name = credential.get("name") or ""
        env_vars = credential.get("env_vars") or ([name] if name else [])
        env_vars = [v for v in env_vars if isinstance(v, str) and v]
        if not env_vars:
            continue
        slots.append((credential.get("description") or name or env_vars[0], env_vars))
    return slots


def discovery_slots(profile: dict) -> list[tuple[str, list[str]]]:
    """Best-effort slots for discovery-only profiles (no credentials block).

    The discovery section references credential names; without a credentials
    block there are no env_vars to look up, so each entry is prompted by name
    and used as its own environment variable (uppercased when it looks like
    a bare identifier).
    """
    discovery = profile.get("discovery")
    if not isinstance(discovery, dict):
        return []
    names = discovery.get("credentials")
    if not isinstance(names, list):
        return []
    slots: list[tuple[str, list[str]]] = []
    for entry in names:
        if isinstance(entry, str) and entry:
            env = (
                entry
                if any(c in entry for c in ("_", "-")) or entry.isupper()
                else entry.upper()
            )
            env = env.replace("-", "_")
            slots.append((entry, [env]))
        elif isinstance(entry, dict):
            for key in ("env_var", "env", "name"):
                if isinstance(entry.get(key), str) and entry[key]:
                    slots.append((entry.get("description") or entry[key], [entry[key]]))
                    break
    return slots


def prompt_secret(prompt: str) -> str:
    with warnings.catch_warnings():
        # getpass can otherwise fall back to reading with terminal echo on.
        warnings.simplefilter("error", getpass.GetPassWarning)
        return getpass.getpass(f"{prompt} (Enter to skip): ")


def collect_credentials_interactive(
    slots: list[tuple[str, list[str]]],
) -> dict[str, str]:
    """Prompt once per slot; map the value onto every alias env var."""
    replacements: dict[str, str] = {}
    for description, env_vars in slots:
        primary = env_vars[0]
        value = prompt_secret(f"{description} [{primary}]")
        if value.strip():
            for env_var in env_vars:
                replacements[env_var] = value
    return replacements


def run_lint(profile_path: Path) -> bool:
    result = subprocess.run(  # noqa: S603
        ["openshell", "provider", "profile", "lint", "-f", str(profile_path)],  # noqa: S607
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        print(result.stdout, end="")
        # `lint` rejects an already-imported ID; that is expected when the
        # profile exists, so only fail on other diagnostics.
        if (
            "already exists" in result.stdout
            or "already imported" in result.stdout.lower()
        ):
            print("note: lint reports an already-imported ID (continuing)")
            return True
        print(f"lint failed for {profile_path.name}", file=sys.stderr)
        return False
    return True


def run_import(profile_id: str, profile_path: Path) -> bool:
    result = subprocess.run(  # noqa: S603
        ["openshell", "provider", "profile", "import", "-f", str(profile_path)],  # noqa: S607
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        print(result.stdout, end="")
        lowered = result.stdout.lower()
        if "already exists" in lowered or "already imported" in lowered:
            print(f"note: {profile_id} is already imported (skipping)")
            return False
        print(f"error: import failed for {profile_id}", file=sys.stderr)
        return False
    if result.stdout.strip():
        print(result.stdout, end="")
    print(f"Imported profile {profile_id}.")
    return True


def run_create(
    name: str,
    profile_id: str,
    replacements: dict[str, str],
    use_from_existing: bool,
    credential_args: list[str],
) -> bool:
    command = ["openshell", "provider", "create", "--name", name, "--type", profile_id]
    if use_from_existing:
        command.append("--from-existing")
    else:
        for env_var in credential_args:
            command.extend(("--credential", env_var))
    result = subprocess.run(  # noqa: S603
        command,
        env={**os.environ, **replacements},
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=False,
    )
    if result.returncode:
        print(
            f"OpenShell provider create failed for {name} (exit {result.returncode}).",
            file=sys.stderr,
        )
        return False
    print(f"Created provider {name} (type {profile_id}).")
    return True


def confirm(action: str, auto_yes: bool) -> bool:
    if auto_yes:
        print(f"{action} (--yes, proceeding)")
        return True
    try:
        answer = input(f"{action}? [y/N] ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        print()
        return False
    return answer in {"y", "yes"}


def select_from_menu(prompt: str) -> str:
    try:
        return input(prompt).strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return ""


def cmd_import(
    profiles: dict[str, dict],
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
            path = profiles[pid]["path"]
            print(f"--- {pid} ({path.name})")
            if not run_lint(path) or not run_import(pid, path):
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
            print(f"  {index:>2}  {pid} [{status}] ({profiles[pid]['path'].name})")
        if all(pid in imported for pid in ordered):
            print("All selected profiles are already imported.")
            break
        choice = select_from_menu("Select a profile to import (Enter to finish): ")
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
        path = profiles[selected]["path"]
        print(f"--- {selected} ({path})")
        if not run_lint(path):
            failures += 1
            continue
        if not confirm(f"Import {selected} from {path.name}", auto_yes):
            print(f"Skipped {selected}.")
            skipped += 1
            continue
        if run_import(selected, path):
            imported.add(selected)
            imported_now += 1
        else:
            # run_import already reports already-imported; treat as skip.
            if selected in list_imported_profiles():
                imported.add(selected)
                skipped += 1
            else:
                failures += 1
    print(f"imported: {imported_now}; skipped: {skipped}; failed: {failures}")
    return failures, imported


def cmd_create(
    profiles: dict[str, dict],
    imported: set[str],
    wanted: list[str],
    auto_yes: bool,
) -> int:
    """Create provider instances from imported profiles; returns failure count."""
    try:
        providers = list_providers()
    except (subprocess.CalledProcessError, TypeError, ValueError) as error:
        die(f"OpenShell provider list failed: {error}")
    grouped = group_instances_by_type(providers)
    taken = all_instance_names(providers)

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
            profile = profiles[pid]["profile"]
            existing = grouped.get(pid, [])
            if existing:
                print(
                    f"skip: {pid} already has instance(s): {', '.join(existing)} (--yes)"
                )
                continue
            name = default_instance_name(pid, taken)
            slots = credential_slots(profile)
            use_from_existing = False
            if not slots and discovery_slots(profile):
                use_from_existing = True
                slots = discovery_slots(profile)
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
                and is_required(profile, desc)
            ]
            if slots and not replacements and credential_slots(profile):
                print(f"skip: {pid} needs credentials in the environment for --yes")
                failures += 1
                continue
            if required_missing:
                print(
                    f"skip: {pid} missing required credentials: {', '.join(required_missing)}"
                )
                failures += 1
                continue
            credential_args = sorted(replacements)
            print(f"--- {pid} -> {name}")
            if run_create(name, pid, replacements, use_from_existing, credential_args):
                created += 1
                taken.add(name)
            else:
                failures += 1
        print(f"created: {created}; failed: {failures}")
        return failures

    while True:
        try:
            providers = list_providers()
        except (subprocess.CalledProcessError, TypeError, ValueError) as error:
            print(f"warning: provider refresh failed: {error}", file=sys.stderr)
            providers = []
        grouped = group_instances_by_type(providers)
        taken = all_instance_names(providers)
        print("\nImported profiles (create instances)")
        for index, pid in enumerate(eligible, 1):
            existing = grouped.get(pid, [])
            status = f"instances: {', '.join(existing)}" if existing else "no instances"
            print(f"  {index:>2}  {pid} [{status}]")
        choice = select_from_menu(
            "Select a profile to create a provider from (Enter to finish): "
        )
        if not choice:
            break
        try:
            pid = eligible[int(choice) - 1]
        except (ValueError, IndexError):
            print("Choose a numbered profile.")
            continue
        profile = profiles[pid]["profile"]
        existing = grouped.get(pid, [])
        suggestion = default_instance_name(pid, taken)
        if existing:
            print(f"Existing instance(s) for {pid}: {', '.join(existing)}")
        try:
            raw_name = input(f"Instance name [{suggestion}]: ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            continue
        name = raw_name or suggestion
        if not name:
            print("Instance name cannot be empty.")
            continue
        if name in taken:
            print(f"A provider named {name} already exists; choose another name.")
            continue
        slots = credential_slots(profile)
        use_from_existing = False
        if not slots:
            disco = discovery_slots(profile)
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
                replacements = collect_credentials_interactive(slots)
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
                if use_from_existing or not credential_slots(profile):
                    pass
                elif not confirm(f"Create {name} without credentials", auto_yes):
                    print(f"Skipped {name}.")
                    continue
        credential_args = sorted(replacements)
        if slots and credential_slots(profile):
            missing = [
                envs[0]
                for desc, envs in credential_slots(profile)
                if not any(replacements.get(e, "").strip() for e in envs)
                and is_required(profile, desc)
            ]
            if missing:
                print(f"Missing required credentials: {', '.join(missing)}")
                if not confirm(f"Create {name} anyway", auto_yes):
                    print(f"Skipped {name}.")
                    continue
        if use_from_existing:
            detail = "--from-existing"
        elif credential_args:
            detail = f"--credential {', '.join(credential_args)}"
        else:
            detail = "no credentials"
        if not confirm(f"Create provider {name} from {pid} ({detail})", auto_yes):
            print(f"Skipped {name}.")
            continue
        if run_create(name, pid, replacements, use_from_existing, credential_args):
            created += 1
        else:
            failures += 1
    print(f"created: {created}; failed: {failures}")
    return failures


def is_required(profile: dict, description: str) -> bool:
    for credential in profile.get("credentials") or []:
        if not isinstance(credential, dict):
            continue
        if (credential.get("description") or credential.get("name")) == description:
            return bool(credential.get("required", True))
    return True


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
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
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    check_openshell()
    profile_dir = args.profile_dir
    if not sys.stdin.isatty() and not args.yes:
        print(
            "Run this helper from an interactive terminal, or pass --yes.",
            file=sys.stderr,
        )
        return 1
    profiles = load_profiles(profile_dir)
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
    try:
        imported = list_imported_profiles()
    except SystemExit:
        raise
    except Exception as error:  # noqa: BLE001
        print(f"OpenShell provider profile list failed: {error}", file=sys.stderr)
        return 1

    status = 0
    do_import = not args.only_create
    do_create = not args.only_import
    try:
        if do_import:
            failures, imported = cmd_import(profiles, imported, wanted, args.yes)
            status += failures
        if do_create:
            # Refresh: imports above may have added profiles.
            try:
                imported = list_imported_profiles()
            except Exception as error:  # noqa: BLE001
                print(f"warning: profile refresh failed: {error}", file=sys.stderr)
            status += cmd_create(profiles, imported, wanted, args.yes)
    except subprocess.CalledProcessError as error:
        print(f"OpenShell command failed (exit {error.returncode}).", file=sys.stderr)
        return 1
    except FileNotFoundError as error:
        if error.filename == "openshell":
            print(
                "OpenShell CLI not found. Run this helper on the gateway host.",
                file=sys.stderr,
            )
            return 1
        raise
    except (TypeError, ValueError) as error:
        print(f"Setup failed: {error}", file=sys.stderr)
        return 1
    return 1 if status else 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (EOFError, KeyboardInterrupt):
        raise SystemExit("\nInterrupted.")
