"""Remove what ExOShell created, before you remove the package.

Lists, then (after asking) deletes: launcher sandboxes, ExOShell provider
instances (they hold stored credentials), imported ExOShell provider profiles,
local and downloaded images, and ExOShell's state files. It never touches your
configuration in ~/.config/exoshell, the OpenShell gateway, or Podman itself.
Afterwards remove the package with `pipx uninstall exoshell` or
`uv tool uninstall exoshell`.

  exoshell uninstall --dry-run     # show what would be removed
  exoshell uninstall               # ask before each group
  exoshell uninstall --yes         # no questions; keeps providers and profiles
  exoshell uninstall --yes --include-providers
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from exoshell import images, state
from exoshell.providers import definitions
from exoshell.providers.gateway import Gateway, GatewayError
from exoshell.providers.ui import prompter_for


@dataclass
class Group:
    title: str
    items: list[str]
    remove: Callable[[str], bool]
    sensitive: bool = False
    note: str = ""
    removed: list[str] = field(default_factory=list)


def _run(command: list[str]) -> subprocess.CompletedProcess[str] | None:
    try:
        return subprocess.run(  # noqa: S603
            command, capture_output=True, text=True, check=False, timeout=120
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return None


def _delete(command: list[str]) -> bool:
    result = _run(command)
    if result is None or result.returncode:
        detail = (result.stderr or result.stdout).strip() if result else "not available"
        print(f"  error: {' '.join(command)}: {detail}", file=sys.stderr)
        return False
    return True


def find_sandboxes() -> list[str]:
    result = _run(
        [
            "openshell",
            "sandbox",
            "list",
            "--selector",
            "managed-by=exoshell",
            "-o",
            "json",
        ]
    )
    if result is None or result.returncode:
        return []
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError:
        return []
    if isinstance(payload, dict):
        payload = next(
            (payload[k] for k in ("sandboxes", "items", "data") if k in payload), []
        )
    names = [e.get("name") for e in payload if isinstance(e, dict)]
    return sorted(n for n in names if isinstance(n, str))


def find_providers(profile_ids: set[str]) -> list[str]:
    try:
        providers = Gateway().instances()
    except (OSError, GatewayError):
        return []
    return sorted(p.name for p in providers if p.type in profile_ids)


def find_profiles(profile_ids: set[str]) -> list[str]:
    try:
        return sorted(Gateway().imported_profile_ids() & profile_ids)
    except (OSError, GatewayError):
        return []


def find_images() -> list[str]:
    result = _run(["podman", "images", "--format", "{{.Repository}}:{{.Tag}}"])
    if result is None or result.returncode:
        return []
    wanted = {images.LEGACY_LOCAL_IMAGE, images.CHECKOUT_BASE_IMAGE}
    return sorted(
        ref
        for ref in set(result.stdout.split())
        if ref in wanted or ref.startswith(f"{images.REGISTRY_IMAGE}:")
    )


def find_state_files() -> list[str]:
    directory = state.state_dir()
    names = ("stamp.toml", "trusted-configs.toml")
    return [str(directory / n) for n in names if (directory / n).is_file()]


def find_oauth_state() -> list[str]:
    path = state.state_dir() / "oauth" / "atlassian-mcp.json"
    return [str(path)] if path.is_file() else []


def remove_state_file(path: str) -> bool:
    try:
        Path(path).unlink()
        directory = state.state_dir()
        for parent in (Path(path).parent, directory):
            if parent.is_dir() and not any(parent.iterdir()):
                parent.rmdir()
    except OSError as error:
        print(f"  error: {path}: {error}", file=sys.stderr)
        return False
    return True


def build_groups() -> list[Group]:
    ids = set(definitions.load_profiles())
    return [
        Group(
            "sandboxes created by the launcher",
            find_sandboxes(),
            lambda n: _delete(["openshell", "sandbox", "delete", n]),
        ),
        Group(
            "provider instances (hold stored credentials)",
            find_providers(ids),
            lambda n: _delete(["openshell", "provider", "delete", n]),
            sensitive=True,
        ),
        Group(
            "imported provider profiles",
            find_profiles(ids),
            lambda n: _delete(["openshell", "provider", "profile", "delete", n]),
            sensitive=True,
        ),
        Group(
            "OAuth authorization state (holds a refresh token)",
            find_oauth_state(),
            remove_state_file,
            sensitive=True,
        ),
        Group(
            "images",
            find_images(),
            lambda n: _delete(["podman", "rmi", n]),
        ),
        Group("state files", find_state_files(), remove_state_file),
    ]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="exoshell uninstall",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="list what would be removed, remove nothing",
    )
    parser.add_argument(
        "-y",
        "--yes",
        "--assume-yes",
        dest="yes",
        action="store_true",
        help="do not ask; provider instances and profiles are kept unless "
        "--include-providers is given",
    )
    parser.add_argument(
        "--include-providers",
        action="store_true",
        help="with --yes, also remove provider instances and profiles",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    failed = False
    for group in build_groups():
        print(f"{group.title}: {len(group.items) or 'none'}")
        for item in group.items:
            print(f"  {item}")
        if not group.items or args.dry_run:
            continue
        if group.sensitive and args.yes and not args.include_providers:
            print("  kept (holds credentials; add --include-providers to remove)")
            continue
        if not prompter_for(args.yes).confirm(f"remove these {group.title}"):
            print("  kept")
            continue
        for item in group.items:
            if group.remove(item):
                group.removed.append(item)
            else:
                failed = True
        print(f"  removed {len(group.removed)} of {len(group.items)}")
    if args.dry_run:
        print("dry run: nothing was removed")
    print(
        "Your configuration in ~/.config/exoshell was left alone. Finish by "
        "removing the package: `pipx uninstall exoshell` or `uv tool uninstall exoshell`."
    )
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
