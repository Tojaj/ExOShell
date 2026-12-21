"""Where a provider instance gets its credentials.

A source is chosen in code from the profile ID, never from the profile file, so
a profile can never make ExOShell run a host command.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Protocol

from exoshell.providers import definitions
from exoshell.providers.ui import NeedsInput, Prompter


@dataclass(frozen=True)
class Acquired:
    """Credential values keyed by every alias env var, plus what is missing."""

    values: dict[str, str] = field(default_factory=dict)
    # Required slots without a value, as "A or B" over the slot's aliases.
    missing: list[str] = field(default_factory=list)
    # Create with --from-existing (discovery-only profiles) instead of --credential.
    from_existing: bool = False
    # The profile defines no credentials at all.
    credential_free: bool = False


class CredentialSource(Protocol):
    refreshable: bool

    def acquire(
        self,
        definition: definitions.Definition,
        instance_name: str,
        ui: Prompter,
        env: Mapping[str, str],
    ) -> Acquired: ...

    def replacement(
        self,
        slots: list[definitions.Slot],
        ui: Prompter,
        env: Mapping[str, str],
    ) -> dict[str, str]: ...


class EnvOrPrompt:
    """Take a value from the environment when set, else ask for it (no echo)."""

    refreshable = False

    def acquire(
        self,
        definition: definitions.Definition,
        instance_name: str,
        ui: Prompter,
        env: Mapping[str, str],
    ) -> Acquired:
        profile = definition.profile
        slots = definitions.credential_slots(profile)
        from_existing = False
        if not slots:
            slots = definitions.discovery_slots(profile)
            if not slots:
                return Acquired(credential_free=True)
            from_existing = True
            ui.info("No credentials block; using --from-existing with prompted values.")
        values: dict[str, str] = {}
        missing: list[str] = []
        for description, aliases in slots:
            value = self._value(description, aliases, ui, env)
            if value.strip():
                values.update(dict.fromkeys(aliases, value))
            elif not from_existing and definitions.is_required(profile, description):
                missing.append(" or ".join(aliases))
        return Acquired(values, missing, from_existing)

    def replacement(
        self,
        slots: list[definitions.Slot],
        ui: Prompter,
        env: Mapping[str, str],
    ) -> dict[str, str]:
        """New values for the given stored slots; slots without one are left out."""
        values: dict[str, str] = {}
        for description, aliases in slots:
            value = self._value(description, aliases, ui, env)
            if value.strip():
                values.update(dict.fromkeys(aliases, value))
        return values

    @staticmethod
    def _value(
        description: str, aliases: list[str], ui: Prompter, env: Mapping[str, str]
    ) -> str:
        for alias in aliases:
            if env.get(alias, "").strip() and ui.confirm(
                f"Use ${alias} from the environment for {description}", default=True
            ):
                return env[alias]
        try:
            return ui.secret(f"{description} [{aliases[0]}]")
        except NeedsInput:
            return ""


_ENV_OR_PROMPT = EnvOrPrompt()


def source_for(profile_id: str) -> CredentialSource:
    """The credential source for a profile (always the default for now)."""
    return _ENV_OR_PROMPT
