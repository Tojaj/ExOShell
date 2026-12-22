"""Compare and merge provider profiles for refresh (ADR-0062, ADR-0077).

Profile import is create-only, so refreshing means: take the definition, keep
the fields the gateway owns (such as resource_version) from the live profile,
and update. Profiles are compared as data, so formatting differences and
defaults the gateway fills in never count as changes.
"""

from __future__ import annotations

import copy
import difflib
from typing import Any

import yaml

# Fields the gateway sets on an exported profile; a definition never has them.
GATEWAY_FIELDS = ("resource_version", "source", "scope")
# A definition without these is incomplete, and applying it would remove access.
REQUIRED_FIELDS = ("description", "endpoints", "binaries")
# OpenShell's category for a profile that names none.
DEFAULT_CATEGORY = "other"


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
    """Return the definition as an update of the live profile.

    Gateway fields and annotations that only the live profile has are kept.
    """
    for key in REQUIRED_FIELDS:
        if key not in definition:
            raise ValueError(f"{source} has no '{key}' to copy")
    wanted = dict(definition)
    if "category" in live:
        wanted.setdefault("category", DEFAULT_CATEGORY)
    wanted.update({key: live[key] for key in GATEWAY_FIELDS if key in live})
    wanted["annotations"] = {
        **(live.get("annotations") or {}),
        **(definition.get("annotations") or {}),
    }
    return _like(live, wanted)


def _like(live: Any, wanted: Any) -> Any:
    """Return ``wanted`` in the shape of ``live``: its key order and its defaults.

    The gateway exports unset fields as empty values. Keeping those makes the
    diff show only what changes.
    """
    if isinstance(live, dict) and isinstance(wanted, dict):
        shaped = {
            key: _like(value, wanted[key]) if key in wanted else copy.deepcopy(value)
            for key, value in live.items()
            if key in wanted or not value
        }
        added = {k: copy.deepcopy(v) for k, v in wanted.items() if k not in live}
        return shaped | {k: v for k, v in added.items() if v}
    if isinstance(live, list) and isinstance(wanted, list):
        pairs = [_like(a, b) for a, b in zip(live, wanted, strict=False)]
        return pairs + copy.deepcopy(wanted[len(pairs) :])
    return copy.deepcopy(wanted)


def _normalize(value: Any) -> Any:
    """Drop empty values: OpenShell treats them the same as an absent field."""
    if isinstance(value, dict):
        items = {k: _normalize(v) for k, v in value.items()}
        return {k: v for k, v in items.items() if v}
    if isinstance(value, list):
        return [_normalize(item) for item in value]
    return value


def differs(live: dict[str, Any], merged: dict[str, Any]) -> bool:
    """Whether the profiles differ in meaning (not just formatting)."""
    return _normalize(live) != _normalize(merged)


def credential_changes(live: dict[str, Any], merged: dict[str, Any]) -> list[str]:
    """Describe changed credential definitions, which affect existing instances."""
    before, after = (
        {c.get("name"): _normalize(c) for c in p.get("credentials") or []}
        for p in (live, merged)
    )
    notes = [f"new credential {name}" for name in after if name not in before]
    notes += [f"removed credential {name}" for name in before if name not in after]
    notes += [
        f"changed credential {name}"
        for name in after
        if name in before and before[name] != after[name]
    ]
    return notes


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
