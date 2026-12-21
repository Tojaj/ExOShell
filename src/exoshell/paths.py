"""Locate ExOShell data files (provider profiles, overlays) across layers.

Data directories are searched in this order, and the first file with a given
name wins (ADR-0059):

1. ``$EXOSHELL_DATA_DIRS`` (``os.pathsep``-separated absolute paths),
2. ``$XDG_CONFIG_HOME/exoshell`` (default ``~/.config/exoshell``),
3. the source checkout, when running from one,
4. ``/etc/exoshell``,
5. ``/usr/share/exoshell``,
6. the bundled data: ``exoshell/data`` in an installed package, the
   repository root in a checkout.

The working directory is never searched: it is not a trusted source of
profiles or overlays (ADR-0058).
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from pathlib import Path

DATA_DIRS_ENV = "EXOSHELL_DATA_DIRS"
SYSTEM_CONFIG_DIR = Path("/etc/exoshell")
SYSTEM_DATA_DIR = Path("/usr/share/exoshell")
# An installed wheel carries the data below the package; a checkout keeps it at
# the repository root next to src/.
_PACKAGE_DATA = Path(__file__).resolve().parent / "data"
BUNDLED_ROOT = (
    _PACKAGE_DATA if _PACKAGE_DATA.is_dir() else Path(__file__).resolve().parents[2]
)


def user_config_dir() -> Path:
    """Return the per-user directory, using ~/.config for unset or relative XDG."""
    xdg_home = os.environ.get("XDG_CONFIG_HOME", "")
    base = Path(xdg_home) if Path(xdg_home).is_absolute() else Path.home() / ".config"
    return base / "exoshell"


def is_source_checkout(root: Path = BUNDLED_ROOT) -> bool:
    """Whether the bundled data lives in a git checkout rather than an install."""
    return (root / ".git").exists()


def data_dirs(
    *,
    bundled: Path = BUNDLED_ROOT,
    system_dirs: Sequence[Path] = (SYSTEM_CONFIG_DIR, SYSTEM_DATA_DIR),
) -> list[Path]:
    """Return candidate data directories, highest precedence first."""
    candidates: list[Path] = []
    for entry in os.environ.get(DATA_DIRS_ENV, "").split(os.pathsep):
        # Relative entries would depend on the caller's directory; skip them.
        if entry and Path(entry).is_absolute():
            candidates.append(Path(entry))
    candidates.append(user_config_dir())
    if is_source_checkout(bundled):
        candidates.append(bundled)
    candidates.extend(system_dirs)
    candidates.append(bundled)
    unique: list[Path] = []
    for candidate in candidates:
        if candidate not in unique:
            unique.append(candidate)
    return unique


def resource_dirs(kind: str, **options: object) -> list[Path]:
    """Return existing ``<data dir>/<kind>`` directories, highest precedence first."""
    return [
        directory / kind
        for directory in data_dirs(**options)  # type: ignore[arg-type]
        if (directory / kind).is_dir()
    ]


def list_resources(
    kind: str, pattern: str = "*.yaml", **options: object
) -> dict[str, Path]:
    """Union files of one kind by name; a higher-precedence file shadows the rest."""
    found: dict[str, Path] = {}
    for directory in resource_dirs(kind, **options):
        for path in sorted(directory.glob(pattern)):
            if path.is_file():
                found.setdefault(path.name, path)
    return dict(sorted(found.items()))


def find_resource(kind: str, name: str, **options: object) -> Path | None:
    """Return the highest-precedence file called ``name``, or None."""
    return list_resources(kind, name, **options).get(name)


def find_relative_file(relative: Path, **options: object) -> Path | None:
    """Find a data file by its relative path, such as ``policies/policy.yaml``.

    Only plain relative paths are looked up; absolute paths and ``..`` never
    leave the data directories.
    """
    if relative.is_absolute() or ".." in relative.parts or not relative.parts:
        return None
    for directory in data_dirs(**options):  # type: ignore[arg-type]
        candidate = directory / relative
        if candidate.is_file():
            return candidate
    return None


def find_dir(kind: str, name: str, **options: object) -> Path | None:
    """Return the highest-precedence directory ``<data dir>/<kind>/<name>``."""
    for directory in resource_dirs(kind, **options):
        if (directory / name).is_dir():
            return directory / name
    return None
