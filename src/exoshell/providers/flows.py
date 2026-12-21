"""Provider flows: the steps behind each `exoshell providers` verb.

Flows talk to OpenShell through a ``Gateway`` and to the user through a
``Prompter``. They never exit the process; they return a ``Result``.
"""

from __future__ import annotations

import getpass
import os
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from exoshell.providers import credentials, definitions, refresh, steps
from exoshell.providers.gateway import Gateway, GatewayError, Instance
from exoshell.providers.ui import Prompter


@dataclass
class Result:
    done: list[str] = field(default_factory=list)
    skipped: list[tuple[str, str]] = field(default_factory=list)
    failed: list[tuple[str, str]] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.failed

    def summary(self, verb: str) -> str:
        return (
            f"{verb}: {len(self.done)}; skipped: {len(self.skipped)}; "
            f"failed: {len(self.failed)}"
        )


class _AddSession:
    def __init__(
        self,
        gateway: Gateway,
        ui: Prompter,
        defs: dict[str, definitions.Definition],
        assume_yes: bool,
        env: Mapping[str, str],
    ) -> None:
        self.gateway = gateway
        self.ui = ui
        self.defs = defs
        self.assume_yes = assume_yes
        self.env = env
        self.result = Result()
        self.imported = gateway.imported_profile_ids()
        self.by_type: dict[str, list[str]] = {}
        self.taken: set[str] = set()
        for instance in gateway.instances():
            self.by_type.setdefault(instance.type, []).append(instance.name)
            self.taken.add(instance.name)

    def _fail(self, pid: str, reason: str) -> None:
        self.ui.warn(f"error: {pid}: {reason}")
        self.result.failed.append((pid, reason))

    def _skip(self, pid: str, reason: str) -> None:
        self.ui.info(f"skip: {pid} {reason}")
        self.result.skipped.append((pid, reason))

    def _ensure_imported(self, pid: str, definition: definitions.Definition) -> bool:
        if pid in self.imported:
            return True
        path = definition.path
        self.ui.info(f"--- importing {pid} ({path.name})")
        if not steps.lint_profile(self.gateway, self.ui, path):
            self._fail(pid, "lint failed")
            return False
        imported_now = steps.import_profile(self.gateway, self.ui, pid, path)
        # Already imported elsewhere counts as imported.
        if not imported_now and pid not in self.gateway.imported_profile_ids():
            self._fail(pid, "import failed")
            return False
        self.imported.add(pid)
        return True

    def add(self, pid: str, name: str | None) -> None:
        definition = self.defs.get(pid)
        if definition is None:
            self._fail(pid, "no local definition")
            return
        existing = self.by_type.get(pid, [])
        if existing and self.assume_yes and name is None:
            self._skip(pid, f"already has instance(s): {', '.join(existing)} (--yes)")
            return
        if existing:
            self.ui.info(f"Existing instance(s) for {pid}: {', '.join(existing)}")
        if not self._ensure_imported(pid, definition):
            return
        suggestion = definitions.default_instance_name(pid, self.taken)
        chosen = name
        if chosen is None:
            chosen = suggestion
            if not self.assume_yes:
                chosen = self.ui.text(f"Instance name [{suggestion}]: ") or suggestion
        if chosen in self.taken:
            self._fail(pid, f"a provider named {chosen} already exists")
            return
        self.ui.info(f"--- {pid} -> {chosen}")

        source = credentials.source_for(pid)
        try:
            acquired = source.acquire(definition, chosen, self.ui, self.env)
        except getpass.GetPassWarning:
            self._fail(
                pid,
                "unable to disable terminal echo; run from an interactive terminal",
            )
            return
        except credentials.CredentialError as error:
            self._fail(pid, str(error))
            return
        if acquired.missing:
            names = ", ".join(acquired.missing)
            if self.assume_yes:
                self._fail(
                    pid,
                    f"missing required credentials: {names} (set them to use --yes)",
                )
                return
            self.ui.info(f"Missing required credentials: {names}")
            if not self.ui.confirm(f"Create {chosen} anyway"):
                self._skip(pid, "not created")
                return
        elif (
            not acquired.values
            and not acquired.credential_free
            and not acquired.from_existing
            and not self.ui.confirm(f"Create {chosen} without credentials")
        ):
            self._skip(pid, "not created")
            return
        if acquired.credential_free:
            self.ui.info("Credential-free profile; creating without credentials.")
            detail = "no credentials"
        elif acquired.from_existing:
            detail = "--from-existing"
        elif acquired.values:
            detail = f"--credential {', '.join(sorted(acquired.values))}"
        else:
            detail = "no credentials"
        if not self.ui.confirm(f"Create provider {chosen} from {pid} ({detail})"):
            self._skip(pid, "not created")
            return
        try:
            self.gateway.create(
                chosen, pid, acquired.values, from_existing=acquired.from_existing
            )
        except GatewayError as error:
            self._fail(pid, str(error))
            return
        self.ui.info(f"Created provider {chosen} (type {pid}).")
        self.taken.add(chosen)
        self.by_type.setdefault(pid, []).append(chosen)
        self.result.done.append(chosen)

    def menu(self) -> None:
        while True:
            candidates = sorted(p for p in self.defs if p not in self.by_type)
            if not candidates:
                self.ui.info("Every local profile already has an instance.")
                return
            choice = self.ui.choose("Profiles without an instance", candidates)
            if choice is None:
                return
            self.add(candidates[choice], None)


def add(
    gateway: Gateway,
    ui: Prompter,
    defs: dict[str, definitions.Definition],
    ids: list[str],
    *,
    name: str | None = None,
    assume_yes: bool = False,
    env: Mapping[str, str] | None = None,
) -> Result:
    """Import profiles if needed and create an instance of each.

    With no ``ids`` a menu of profiles without an instance is shown. With
    ``assume_yes`` a profile that already has an instance is skipped (unless
    ``name`` asks for another) and secrets come only from the environment.
    """
    session = _AddSession(
        gateway, ui, defs, assume_yes, os.environ if env is None else env
    )
    if ids:
        for pid in ids:
            session.add(pid, name)
    else:
        session.menu()
    return session.result


def _stored_slots(
    instance: Instance, defs: dict[str, definitions.Definition]
) -> list[definitions.Slot]:
    """Credential slots an instance stores; custom types use their stored keys."""
    definition = defs.get(instance.type)
    if definition is None:
        return [(key, [key]) for key in instance.credential_keys]
    return definitions.stored_credentials(instance.credential_keys, definition.profile)


def rotate(
    gateway: Gateway,
    ui: Prompter,
    defs: dict[str, definitions.Definition],
    names: list[str],
    *,
    assume_yes: bool = False,
    env: Mapping[str, str] | None = None,
) -> Result:
    """Replace stored credentials of existing instances.

    With no ``names`` a menu of instances with stored credentials is shown.
    With ``assume_yes`` new values come only from the environment, and slots
    without one are left unchanged.
    """
    env = os.environ if env is None else env
    result = Result()
    instances = {i.name: i for i in gateway.instances()}

    def rotate_one(instance: Instance, slots: list[definitions.Slot]) -> None:
        source = credentials.source_for(instance.type)
        try:
            values = source.replacement(instance.name, slots, ui, env)
        except getpass.GetPassWarning:
            ui.warn(f"error: {instance.name}: unable to disable terminal echo")
            result.failed.append((instance.name, "unable to disable terminal echo"))
            return
        except credentials.CredentialError as error:
            ui.warn(f"error: {instance.name}: {error}")
            result.failed.append((instance.name, str(error)))
            return
        if not values:
            if assume_yes:
                wanted = ", ".join(" or ".join(aliases) for _, aliases in slots)
                reason = f"no value in the environment for {wanted}"
                ui.warn(f"error: {instance.name}: {reason}")
                result.failed.append((instance.name, reason))
            else:
                ui.info("No replacements entered.")
                result.skipped.append((instance.name, "no replacements entered"))
            return
        if not ui.confirm(
            f"Save replacements for {instance.name} ({', '.join(values)})"
        ):
            ui.info(f"Skipped {instance.name}.")
            result.skipped.append((instance.name, "declined"))
            return
        try:
            gateway.set_credentials(instance.name, values)
        except GatewayError as error:
            ui.warn(f"error: {error}")
            result.failed.append((instance.name, str(error)))
            return
        ui.info(f"Saved credential replacements for {instance.name}.")
        result.done.append(instance.name)

    if names:
        for name in names:
            instance = instances.get(name)
            if instance is None:
                ui.warn(f"error: {name}: no such provider instance")
                result.failed.append((name, "no such provider instance"))
                continue
            slots = _stored_slots(instance, defs)
            if not slots:
                ui.info(f"skip: {name} has no stored credentials")
                result.skipped.append((name, "no stored credentials"))
                continue
            rotate_one(instance, slots)
        return result

    while True:
        rotatable = sorted(
            (i for i in instances.values() if _stored_slots(i, defs)),
            key=lambda i: i.name,
        )
        if not rotatable:
            ui.info("No provider instances with stored credentials.")
            return result
        choice = ui.choose(
            "Provider instances with stored credentials",
            [f"{i.name} ({i.type})" for i in rotatable],
        )
        if choice is None:
            return result
        rotate_one(rotatable[choice], _stored_slots(rotatable[choice], defs))


@dataclass
class SyncResult:
    updated: list[str] = field(default_factory=list)
    current: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    stale: list[str] = field(default_factory=list)  # only filled by check runs
    failed: list[str] = field(default_factory=list)
    # Credentials kept fresh by their source (for example OAuth access tokens).
    refreshed: list[str] = field(default_factory=list)
    needs_rotate: list[str] = field(default_factory=list)
    token_failed: list[str] = field(default_factory=list)
    pending: list[str] = field(default_factory=list)  # only filled by check runs

    @property
    def complete(self) -> bool:
        """No profile was left out, failed or (in a check) still out of date."""
        return not (self.skipped or self.failed or self.stale)

    @property
    def ok(self) -> bool:
        return not (self.failed or self.token_failed)

    @property
    def attention(self) -> bool:
        """Something is out of date (check runs)."""
        return bool(self.stale or self.pending)

    def summary(self) -> str:
        """One line of counts; names appear only for groups that need attention."""
        parts = [f"{len(self.current)} up to date"]
        for label, names in (
            ("out of date", self.stale),
            ("updated", self.updated),
            ("skipped", self.skipped),
            ("failed", self.failed),
        ):
            if names:
                parts.append(f"{len(names)} {label} ({', '.join(names)})")
        line = "summary: " + ", ".join(parts)
        tokens = [
            f"{len(names)} {label} ({', '.join(names)})"
            for label, names in (
                ("refreshed", self.refreshed),
                ("to refresh", self.pending),
                ("need rotate", self.needs_rotate),
                ("failed", self.token_failed),
            )
            if names
        ]
        return f"{line}; credentials: {', '.join(tokens)}" if tokens else line


def _apply_profile(
    gateway: Gateway, ui: Prompter, profile_id: str, merged: dict[str, Any]
) -> bool:
    with tempfile.TemporaryDirectory(prefix="exoshell-profile-") as directory:
        path = Path(directory) / f"{profile_id}.yaml"
        path.write_text(refresh.dump(merged), encoding="utf-8")
        if not steps.lint_profile(gateway, ui, path):
            return False
        try:
            output = gateway.update_profile(profile_id, path)
        except GatewayError as error:
            if error.output:
                ui.info(error.output.rstrip("\n"))
            ui.warn(f"error: {error}")
            return False
    if output.strip():
        ui.info(output.rstrip("\n"))
    return True


def sync(
    gateway: Gateway,
    ui: Prompter,
    defs: dict[str, definitions.Definition],
    ids: list[str],
    *,
    check: bool = False,
    credential_types: set[str] | None = None,
) -> SyncResult:
    """Bring what exists up to date: imported profiles and refreshable credentials.

    Profiles: shows the diff and any widening of access, asks before each
    update (the prompter decides whether that is automatic), lints and updates
    (ADR-0062). Credentials: instances whose source can refresh without a
    browser (OAuth access tokens) get a new value; those without usable state
    are reported as needing `rotate`, not as failures. ``credential_types``
    limits that to instances of those profile types (None means all). With
    ``check`` nothing is changed. Never imports profiles or creates instances.
    """
    result = SyncResult()
    for profile_id in ids:
        entry = defs.get(profile_id)
        if entry is None:
            ui.info(f"skip: {profile_id} has no definition (custom profile?)")
            result.skipped.append(profile_id)
            continue
        try:
            live = gateway.export_profile(profile_id)
        except GatewayError as error:
            if error.output:
                ui.warn(error.output.rstrip("\n"))
            ui.warn(f"error: {error}")
            result.failed.append(profile_id)
            continue
        try:
            merged = refresh.merge(live, entry.profile, str(entry.path))
        except ValueError as error:
            ui.warn(f"error: {error}")
            result.failed.append(profile_id)
            continue
        if not refresh.differs(live, merged):
            ui.info(f"up to date: {profile_id}")
            result.current.append(profile_id)
            continue
        ui.info(f"--- {profile_id} ({entry.path})")
        diff = refresh.unified_diff(live, merged)
        if diff:
            ui.info(diff.rstrip("\n"))
        for note in refresh.widening(live, merged):
            ui.info(f"warning: widens access: {note}")
        if check:
            result.stale.append(profile_id)
            continue
        if not ui.confirm(f"update {profile_id}"):
            ui.info(f"skip: {profile_id}")
            result.skipped.append(profile_id)
            continue
        if _apply_profile(gateway, ui, profile_id, merged):
            result.updated.append(profile_id)
        else:
            result.failed.append(profile_id)
    _sync_credentials(gateway, ui, result, check, credential_types)
    return result


def _sync_credentials(
    gateway: Gateway,
    ui: Prompter,
    result: SyncResult,
    check: bool,
    types: set[str] | None,
) -> None:
    for instance in gateway.instances():
        source = credentials.source_for(instance.type)
        if not source.refreshable or (types is not None and instance.type not in types):
            continue
        name = instance.name
        if check:
            health = source.describe(name)
            if health is not None and health.state != "ok":
                result.pending.append(name)
            continue
        try:
            values = source.refresh(name)
        except credentials.ReauthNeeded as error:
            ui.info(f"note: {name}: {error}; run exoshell providers rotate {name}")
            result.needs_rotate.append(name)
            continue
        except credentials.CredentialError as error:
            ui.warn(f"error: {name}: {error}")
            result.token_failed.append(name)
            continue
        if values is None:
            ui.info(
                f"note: {name} has no stored authorization; run exoshell providers rotate {name}"
            )
            result.needs_rotate.append(name)
            continue
        try:
            gateway.set_credentials(name, values)
        except GatewayError as error:
            ui.warn(f"error: {error}")
            result.token_failed.append(name)
            continue
        ui.info(f"refreshed credentials of {name}")
        result.refreshed.append(name)


def remove(
    gateway: Gateway,
    ui: Prompter,
    names: list[str],
) -> Result:
    """Delete provider instances, revoking their authorization where possible.

    A failed revoke is a warning. The local authorization state is cleared only
    after a successful revoke, or when someone confirms it at a prompt; without
    a prompt it is kept. Profiles are never deleted.
    """
    result = Result()
    instances = {i.name: i for i in gateway.instances()}
    for name in names:
        instance = instances.get(name)
        if instance is None:
            ui.warn(f"error: {name}: no such provider instance")
            result.failed.append((name, "no such provider instance"))
            continue
        if not ui.confirm(f"Remove provider {name} (type {instance.type})"):
            ui.info(f"Skipped {name}.")
            result.skipped.append((name, "declined"))
            continue
        source = credentials.source_for(instance.type)
        if source.supports_revoke:
            _revoke(ui, source, name)
        try:
            gateway.delete(name)
        except GatewayError as error:
            ui.warn(f"error: {error}")
            result.failed.append((name, str(error)))
            continue
        ui.info(f"Removed provider {name}.")
        result.done.append(name)
    return result


def _revoke(ui: Prompter, source: credentials.CredentialSource, name: str) -> None:
    try:
        if source.revoke(name, ui):
            ui.info(f"Revoked the authorization of {name}.")
        source.forget(name)
    except credentials.CredentialError as error:
        ui.warn(f"warning: could not revoke {name}: {error}")
        if ui.interactive and ui.confirm(
            "Clear the local authorization state anyway (the token stays valid)"
        ):
            try:
                source.forget(name)
            except credentials.CredentialError as forget_error:
                ui.warn(f"warning: {forget_error}")
        else:
            ui.warn(f"warning: kept the local authorization state of {name}")
