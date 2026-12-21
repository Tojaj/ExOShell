"""Provider status model: what exists, what is stale, what needs attention.

``build_status`` is read-only and UI-free. The terminal command, ``doctor`` and
a future TUI all render this one model.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from exoshell.providers import credentials, definitions, refresh
from exoshell.providers.gateway import Gateway, GatewayError, Instance

# Commands named in "next" actions; kept in one place so renames are one edit.
CMD_ADD = "exoshell providers add"
CMD_ROTATE = "exoshell providers rotate"
CMD_SYNC = "exoshell providers sync"

# Profile states.
NOT_IMPORTED = "not imported"
UP_TO_DATE = "up to date"
STALE = "stale"
CUSTOM = "custom"
UNKNOWN = "unknown"

# Credential states.
CRED_OK = "ok"
CRED_MISSING = "missing"
CRED_NONE_NEEDED = "none needed"
CRED_UNMANAGED = "unmanaged"
CRED_NO_INSTANCE = "no instance"
CRED_TOKEN_OK = "token ok"  # noqa: S105
CRED_TOKEN_EXPIRED = "token expired"  # noqa: S105
CRED_NO_OAUTH = "no OAuth state"


@dataclass(frozen=True)
class InstanceStatus:
    name: str
    credentials: str
    missing: list[str] = field(default_factory=list)
    detail: str = ""

    @property
    def text(self) -> str:
        if self.credentials == CRED_MISSING:
            return f"missing {', '.join(self.missing)}"
        if self.detail and self.credentials != CRED_NO_OAUTH:
            return f"{self.credentials} ({self.detail})"
        return self.credentials


@dataclass(frozen=True)
class ProfileStatus:
    id: str
    state: str
    local: bool
    imported: bool
    instances: list[InstanceStatus]

    @property
    def credentials(self) -> str:
        return CRED_NO_INSTANCE if not self.instances else ""


@dataclass(frozen=True)
class Action:
    command: str
    reason: str
    kind: str  # "sync", "credentials" or "instance"


@dataclass(frozen=True)
class Status:
    profiles: list[ProfileStatus]
    hidden: int
    next: list[Action]

    def summary(self) -> str:
        """One line for `doctor`; empty when nothing needs attention."""
        instances = [i for p in self.profiles for i in p.instances]
        counts = [
            (sum(1 for p in self.profiles if p.state == STALE), "stale profile"),
            (
                sum(
                    1
                    for i in instances
                    if i.credentials in (CRED_MISSING, CRED_NO_OAUTH)
                ),
                "missing credential",
            ),
            (
                sum(1 for i in instances if i.credentials == CRED_TOKEN_EXPIRED),
                "token to refresh",
            ),
            (
                sum(
                    1
                    for p in self.profiles
                    if p.imported and p.local and not p.instances
                ),
                "profile without instance",
            ),
        ]
        parts = [f"{n} {label}{'' if n == 1 else 's'}" for n, label in counts if n]
        return ", ".join(parts)

    def to_json(self) -> dict[str, Any]:
        return {
            "version": 1,
            "profiles": [
                {
                    "id": p.id,
                    "state": p.state,
                    "local": p.local,
                    "imported": p.imported,
                    "instances": [
                        {
                            "name": i.name,
                            "credentials": i.credentials,
                            "missing": i.missing,
                            "detail": i.detail,
                        }
                        for i in p.instances
                    ],
                }
                for p in self.profiles
            ],
            "hidden": self.hidden,
            "next": [
                {"command": a.command, "reason": a.reason, "kind": a.kind}
                for a in self.next
            ],
        }


def instance_credentials(
    instance: Instance, definition: definitions.Definition | None
) -> InstanceStatus:
    """Whether an instance stores every required credential of its profile."""
    if definition is None:
        return InstanceStatus(instance.name, CRED_UNMANAGED)
    slots = definitions.credential_slots(definition.profile)
    if not slots:
        return InstanceStatus(instance.name, CRED_NONE_NEEDED)
    stored = set(instance.credential_keys)
    missing = [
        env_vars[0]
        for description, env_vars in slots
        if definitions.is_required(definition.profile, description)
        and not stored.intersection(env_vars)
    ]
    if missing:
        return InstanceStatus(instance.name, CRED_MISSING, missing)
    # Sources with their own credential (OAuth tokens) report its health.
    health = credentials.source_for(instance.type).describe(instance.name)
    if health is not None:
        label = {
            "ok": CRED_TOKEN_OK,
            "expired": CRED_TOKEN_EXPIRED,
            "none": CRED_NO_OAUTH,
        }[health.state]
        return InstanceStatus(instance.name, label, detail=health.detail)
    return InstanceStatus(instance.name, CRED_OK)


def profile_state(
    gateway: Gateway, profile_id: str, definition: definitions.Definition | None
) -> str:
    if definition is None:
        return CUSTOM
    try:
        live = gateway.export_profile(profile_id)
        merged = refresh.merge(live, definition.profile, str(definition.path))
    except (GatewayError, ValueError):
        return UNKNOWN
    return STALE if refresh.differs(live, merged) else UP_TO_DATE


def build_status(
    gateway: Gateway,
    defs: dict[str, definitions.Definition],
    *,
    show_all: bool = False,
    selection: list[str] | None = None,
) -> Status:
    """Collect profile and instance state from OpenShell (read-only).

    By default only ExOShell profiles that are imported or have an instance are
    listed; the rest are counted. ``show_all`` adds them plus custom profiles
    and instances. ``selection`` limits rows to given profile IDs or instance
    names and implies everything is shown for them.
    """
    imported = gateway.imported_profile_ids()
    instances = gateway.instances()
    by_type: dict[str, list[Instance]] = {}
    for instance in instances:
        by_type.setdefault(instance.type, []).append(instance)

    ids = sorted(set(defs) | imported | set(by_type))
    if selection:
        wanted = set(selection)
        wanted |= {i.type for i in instances if i.name in wanted}
        ids = [pid for pid in ids if pid in wanted]
    rows: list[ProfileStatus] = []
    hidden = 0
    for pid in ids:
        definition = defs.get(pid)
        is_imported = pid in imported
        mine = sorted(by_type.get(pid, []), key=lambda i: i.name)
        shown = bool(selection) or show_all or is_imported or bool(mine)
        if definition is None and not (show_all or selection):
            shown = False  # custom profiles only with --all
        if not shown:
            hidden += 1
            continue
        state = profile_state(gateway, pid, definition) if is_imported else NOT_IMPORTED
        if definition is None and is_imported:
            state = CUSTOM
        rows.append(
            ProfileStatus(
                pid,
                state,
                definition is not None,
                is_imported,
                [instance_credentials(i, definition) for i in mine],
            )
        )
    return Status(rows, hidden, next_actions(rows))


def next_actions(rows: list[ProfileStatus]) -> list[Action]:
    actions: list[Action] = []
    stale = sum(1 for r in rows if r.state == STALE)
    tokens = sum(
        1 for r in rows for i in r.instances if i.credentials == CRED_TOKEN_EXPIRED
    )
    reasons = []
    if stale:
        reasons.append(f"{stale} stale profile{'' if stale == 1 else 's'}")
    if tokens:
        reasons.append(f"{tokens} token{'' if tokens == 1 else 's'} to refresh")
    if reasons:
        actions.append(Action(CMD_SYNC, ", ".join(reasons), "sync"))
    for row in rows:
        for instance in row.instances:
            if instance.credentials == CRED_MISSING:
                reason = f"missing {', '.join(instance.missing)}"
            elif instance.credentials == CRED_NO_OAUTH:
                reason = CRED_NO_OAUTH
            else:
                continue
            actions.append(
                Action(f"{CMD_ROTATE} {instance.name}", reason, "credentials")
            )
        if row.imported and row.local and not row.instances:
            actions.append(Action(f"{CMD_ADD} {row.id}", "no instance", "instance"))
    return actions


def render(status: Status, *, hint_all: bool = True) -> str:
    """Plain-text table, hidden-profile count and next steps."""
    table: list[tuple[str, str, str, str]] = [
        ("PROFILE", "STATE", "INSTANCE", "CREDENTIALS")
    ]
    for row in status.profiles:
        if not row.instances:
            table.append((row.id, row.state, "-", row.credentials or CRED_NO_INSTANCE))
            continue
        for index, instance in enumerate(row.instances):
            table.append(
                (
                    row.id if index == 0 else "",
                    row.state if index == 0 else "",
                    instance.name,
                    instance.text,
                )
            )
    widths = [max(len(line[i]) for line in table) for i in range(3)]
    lines = [
        "  ".join(cell.ljust(widths[i]) for i, cell in enumerate(line[:3]))
        + "  "
        + line[3]
        for line in table
    ]
    out = [line.rstrip() for line in lines]
    if status.hidden and hint_all:
        plural = "" if status.hidden == 1 else "s"
        out.append(
            f"{status.hidden} more profile{plural} available: exoshell providers --all"
        )
    if status.next:
        width = max(len(a.command) for a in status.next)
        out += ["", "Next:"]
        out += [f"  {a.command:<{width}}  # {a.reason}" for a in status.next]
    elif status.profiles:
        out += ["", "Nothing to do."]
    else:
        out.append("No providers to show.")
    return "\n".join(out)
