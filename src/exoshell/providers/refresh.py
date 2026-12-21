"""Compare and merge provider profiles for refresh (ADR-0062).

Profile import is create-only, so refreshing means: take the live profile,
copy the definition's description, endpoints and binaries over it (keeping
deployment metadata such as resource_version), and update. Profiles are
compared as data, so formatting differences never count as changes.
"""

from __future__ import annotations

import copy
import difflib
from typing import Any

import yaml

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
