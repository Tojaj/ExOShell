"""Provider flows: the steps behind each `exoshell providers` verb.

Flows talk to OpenShell through a ``Gateway`` and to the user through a
``Prompter``. They never exit the process; they return a ``Result``.
"""

from __future__ import annotations

import getpass
import os
from collections.abc import Mapping
from dataclasses import dataclass, field

from exoshell.providers import credentials, definitions, steps
from exoshell.providers.gateway import Gateway, GatewayError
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
