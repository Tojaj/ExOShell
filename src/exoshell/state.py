"""Per-user state: where it lives and which version last ran each setup step.

The stamp records the ExOShell version that last pulled the default image and last
brought the provider profiles up to date, so the launcher can tell you when an
upgrade needs those steps repeated. A missing stamp is not an error.
"""

from __future__ import annotations

import os
import tempfile
import tomllib
from pathlib import Path

from exoshell import __version__

IMAGE_KEY = "image_version"
PROFILES_KEY = "profiles_version"
LABELS = {
    IMAGE_KEY: ("sandbox image", "exoshell image pull"),
    PROFILES_KEY: ("provider profiles", "exoshell providers sync"),
}


def state_dir() -> Path:
    """Return ``$XDG_STATE_HOME/exoshell`` (default ``~/.local/state/exoshell``)."""
    state_home = os.environ.get("XDG_STATE_HOME", "")
    base = (
        Path(state_home)
        if Path(state_home).is_absolute()
        else Path.home() / ".local" / "state"
    )
    return base / "exoshell"


def stamp_path() -> Path:
    return state_dir() / "stamp.toml"


def read() -> dict[str, str]:
    """Read the stamp; unreadable or malformed files count as empty."""
    try:
        with stamp_path().open("rb") as stream:
            data = tomllib.load(stream)
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return {}
    return {k: v for k, v in data.items() if isinstance(v, str)}


def record(key: str, version: str = __version__) -> None:
    """Record that ``key`` was last completed by ``version``; never raises."""
    stamp = read()
    stamp[key] = version
    text = "".join(f"{k} = {_quote(v)}\n" for k, v in sorted(stamp.items()))
    try:
        directory = stamp_path().parent
        directory.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            "w", dir=directory, delete=False, encoding="utf-8"
        ) as handle:
            handle.write(text)
        Path(handle.name).replace(stamp_path())
    except OSError:
        pass


def _quote(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def stale(current: str = __version__) -> list[str]:
    """Steps last done by a different version than the one running now."""
    stamp = read()
    return [
        key
        for key in (IMAGE_KEY, PROFILES_KEY)
        if key in stamp and stamp[key] != current
    ]


def notice(current: str = __version__) -> str | None:
    """A one-line hint to run ``exoshell update``, or None when nothing is stale."""
    keys = stale(current)
    if not keys:
        return None
    steps = " and ".join(LABELS[key][0] for key in keys)
    return f"{steps} predate ExOShell {current}; run `exoshell update`"
