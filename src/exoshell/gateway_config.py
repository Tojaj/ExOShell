"""Read Podman driver settings from a local OpenShell gateway config.

Follows the gateway's own discovery (OpenShell 0.1.12): the base file is
``$OPENSHELL_GATEWAY_CONFIG`` or ``$XDG_CONFIG_HOME/openshell/gateway.toml``, and
``*.toml`` drop-ins in ``$OPENSHELL_GATEWAY_CONFIG_DIR`` (empty disables them) or
``gateway.d`` beside the base file apply in lexical order, a later one winning.
The gateway service may run with another environment, so this is advisory.
"""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class PodmanSetting:
    value: str | None
    """The effective ``[openshell.drivers.podman]`` value; None when unset."""
    sources: tuple[Path, ...]
    """Config files that were read; empty when none was found."""


def base_path() -> Path:
    explicit = os.environ.get("OPENSHELL_GATEWAY_CONFIG", "")
    if explicit:
        return Path(explicit)
    config_home = os.environ.get("XDG_CONFIG_HOME", "")
    root = (
        Path(config_home)
        if Path(config_home).is_absolute()
        else Path.home() / ".config"
    )
    return root / "openshell" / "gateway.toml"


def drop_in_dir(base: Path) -> Path | None:
    if "OPENSHELL_GATEWAY_CONFIG_DIR" in os.environ:
        explicit = os.environ["OPENSHELL_GATEWAY_CONFIG_DIR"]
        return Path(explicit) if explicit else None
    return base.parent / "gateway.d"


def sources() -> list[Path]:
    base = base_path()
    found = [base] if base.is_file() else []
    directory = drop_in_dir(base)
    if directory is not None and directory.is_dir():
        found += sorted(p for p in directory.glob("*.toml") if p.is_file())
    return found


def _lookup(data: dict[str, Any], name: str) -> tuple[bool, Any]:
    table: Any = data
    for key in ("openshell", "drivers", "podman"):
        if not isinstance(table, dict) or key not in table:
            return False, None
        table = table[key]
    if isinstance(table, dict) and name in table:
        return True, table[name]
    return False, None


def read_setting(name: str) -> PodmanSetting:
    """Return the effective value; unreadable files raise ``OSError``/``ValueError``."""
    value: str | None = None
    paths = sources()
    for path in paths:
        with path.open("rb") as stream:
            data = tomllib.load(stream)
        present, found = _lookup(data, name)
        if present:
            value = str(found)
    return PodmanSetting(value, tuple(paths))


def read_userns() -> PodmanSetting:
    return read_setting("userns")


def same_userns(left: str | None, right: str) -> bool:
    """Compare two ``userns`` values the way the driver canonicalizes them."""
    if left is None:
        return False

    def canonical(value: str) -> tuple[str, frozenset[str]]:
        mode, _, params = value.strip().partition(":")
        items = frozenset(p.strip().lower() for p in params.split(",") if p.strip())
        return mode.lower(), items

    return canonical(left) == canonical(right)


def userns_hint(expected: str | None = None) -> str | None:
    """Explain a local gateway ``userns`` that will not map the host user.

    Returns None when the setting matches or no local configuration is found.
    """
    from exoshell import images

    want = expected or images.gateway_userns()
    try:
        setting = read_userns()
    except (OSError, ValueError):
        return "could not read the local gateway configuration"
    if not setting.sources or same_userns(setting.value, want):
        return None
    found = f'"{setting.value}"' if setting.value is not None else "unset"
    return (
        f"gateway userns is {found}; set [openshell.drivers.podman] "
        f'userns = "{want}" so the sandbox can write your project files, '
        "then restart the gateway"
    )
