"""Interactively replace stored OpenShell provider credentials."""

from __future__ import annotations

import argparse
import getpass
import sys

import yaml

from exoshell import paths as exoshell_paths
from exoshell.providers import definitions
from exoshell.providers.gateway import Gateway, GatewayError, OpenShellMissing
from exoshell.providers.ui import Prompter, TerminalPrompter


def rotate(
    gateway: Gateway, ui: Prompter, name: str, credentials: list[definitions.Slot]
) -> bool:
    replacements: dict[str, str] = {}
    for description, keys in credentials:
        value = ui.secret(description)
        if value.strip():
            replacements.update(dict.fromkeys(keys, value))

    if not replacements:
        print("No replacements entered.")
        return True

    key_names = ", ".join(replacements)
    if not ui.confirm(f"Save replacements for {name} ({key_names})"):
        print(f"Skipped {name}.")
        return True

    try:
        gateway.set_credentials(name, replacements)
    except GatewayError as error:
        print(error, file=sys.stderr)
        return False

    print(f"Saved credential replacements for {name}.")
    return True


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="exoshell providers rotate", description=__doc__
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="include providers outside the bundled ExOShell profiles",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if not sys.stdin.isatty():
        print(
            "Run this helper from an interactive terminal on the gateway host.",
            file=sys.stderr,
        )
        return 1

    profiles = {}
    for path in exoshell_paths.list_resources("provider-profiles").values():
        profile = yaml.safe_load(path.read_text(encoding="utf-8"))
        profiles[profile["id"]] = profile

    gateway = Gateway()
    ui = TerminalPrompter()
    # OpenShell resolves the gateway and workspace from its active configuration.
    entries = []
    for provider in gateway.instances():
        profile_id = provider.type
        if profile_id in profiles:
            credentials = definitions.stored_credentials(
                provider.credential_keys, profiles[profile_id]
            )
        elif args.all:
            credentials = [(key, [key]) for key in provider.credential_keys]
        else:
            continue
        entries.append((provider.name, profile_id, credentials))
    if not entries:
        if args.all:
            print("No providers found in the active OpenShell workspace.")
        else:
            print("No provider instances match the bundled ExOShell profiles.")
        return 0

    heading = "Providers" if args.all else "ExOShell providers"
    status = 0
    while True:
        print(f"\n{heading} in the active OpenShell workspace")
        for index, (name, profile_id, credentials) in enumerate(entries, 1):
            label = str(index) if credentials else "-"
            suffix = ""
            if not credentials:
                suffix = (
                    " [no matching stored credentials]"
                    if profile_id in profiles
                    else " [no stored credentials]"
                )
            print(f"  {label:>2}  {name} ({profile_id}){suffix}")
        if not any(credentials for _, _, credentials in entries):
            return status

        choice = ui.text("Select a provider (Enter to finish): ")
        if not choice:
            return status
        for index, (name, _, credentials) in enumerate(entries, 1):
            if choice == str(index) and credentials:
                if not rotate(gateway, ui, name, credentials):
                    status = 1
                break
        else:
            print("Choose a numbered provider.")


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (EOFError, KeyboardInterrupt):
        sys.exit("\nRotation interrupted.")
    except getpass.GetPassWarning:
        sys.exit(
            "Unable to disable terminal echo. Run this helper from an interactive terminal."
        )
    except OpenShellMissing:
        sys.exit("OpenShell CLI not found. Run this helper on the gateway host.")
    except GatewayError as error:
        sys.exit(f"Rotation failed: {error}")
