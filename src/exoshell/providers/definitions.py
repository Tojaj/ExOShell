"""Local provider-profile definitions and what they say about credentials."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from exoshell import paths as exoshell_paths

Slot = tuple[str, list[str]]


class DefinitionError(Exception):
    """The requested profile directory cannot be used."""


@dataclass(frozen=True)
class Definition:
    path: Path
    profile: dict[str, Any]


def load_profiles(
    profile_dir: Path | None = None,
    warn: Callable[[str], None] | None = None,
) -> dict[str, Definition]:
    """Load *.yaml profiles keyed by profile id.

    An explicit directory is used alone. Otherwise profiles come from the
    ExOShell data directories, where user files shadow system files of the
    same name (ADR-0059). Unusable files are reported through ``warn`` and
    skipped; a duplicate id keeps the first file.
    """
    import yaml

    def report(message: str) -> None:
        if warn is not None:
            warn(message)

    if profile_dir is None:
        paths = list(exoshell_paths.list_resources("provider-profiles").values())
    else:
        if not profile_dir.is_dir():
            raise DefinitionError(f"profile directory not found: {profile_dir}")
        paths = sorted(profile_dir.glob("*.yaml"))
    profiles: dict[str, Definition] = {}
    for path in paths:
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
        except Exception as error:  # noqa: BLE001
            report(f"skipping {path.name}: {error}")
            continue
        if not isinstance(data, dict) or not isinstance(data.get("id"), str):
            report(f"skipping {path.name}: missing string 'id'")
            continue
        pid = data["id"]
        if pid in profiles:
            report(
                f"duplicate id {pid}: {profiles[pid].path.name} and "
                f"{path.name}; using first"
            )
            continue
        profiles[pid] = Definition(path, data)
    return profiles


def default_instance_name(profile_id: str, taken: set[str]) -> str:
    """Propose an instance name for a profile.

    Strips a trailing `-cli` (exoshell-codex-cli -> exoshell-codex, matching
    docs/get-started.md); `-ro` profiles keep their full id. Appends -2, -3,
    ... while the candidate is taken so repeated instances stay unique.
    """
    base = profile_id.removesuffix("-cli")
    candidate = base
    suffix = 2
    while candidate in taken:
        candidate = f"{base}-{suffix}"
        suffix += 1
    return candidate


def credential_slots(profile: dict[str, Any]) -> list[Slot]:
    """Return [(description, [env_vars])] from a profile's credentials block."""
    slots: list[Slot] = []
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


def discovery_slots(profile: dict[str, Any]) -> list[Slot]:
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
    slots: list[Slot] = []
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


def is_required(profile: dict[str, Any], description: str) -> bool:
    for credential in profile.get("credentials") or []:
        if not isinstance(credential, dict):
            continue
        if (credential.get("description") or credential.get("name")) == description:
            return bool(credential.get("required", True))
    return True


def stored_credentials(
    credential_keys: list[str], profile: dict[str, Any]
) -> list[Slot]:
    """Slots of a profile that an instance actually stores, for rotation."""
    stored = set(credential_keys)
    credentials: list[Slot] = []
    for credential in profile.get("credentials", []):
        name = credential["name"]
        aliases = credential.get("env_vars") or [name]
        keys = [key for key in aliases if key in stored]
        if keys:
            credentials.append((credential.get("description") or name, keys))
    return credentials
