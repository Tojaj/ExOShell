"""Where a provider instance gets its credentials.

A source is chosen in code from the profile ID, never from the profile file, so
a profile can never make ExOShell run a host command.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Protocol

from exoshell.providers import definitions, oauth
from exoshell.providers.ui import NeedsInput, Prompter


class CredentialError(Exception):
    """A credential could not be obtained, refreshed or revoked."""


class ReauthNeeded(CredentialError):
    """The stored authorization is gone or was rejected: run `rotate`."""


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


@dataclass(frozen=True)
class CredentialHealth:
    """State of a source's own credential: "ok", "expired" or "none"."""

    state: str
    detail: str = ""


class CredentialSource(Protocol):
    refreshable: bool
    supports_revoke: bool

    def acquire(
        self,
        definition: definitions.Definition,
        instance_name: str,
        ui: Prompter,
        env: Mapping[str, str],
    ) -> Acquired: ...

    def replacement(
        self,
        instance_name: str,
        slots: list[definitions.Slot],
        ui: Prompter,
        env: Mapping[str, str],
    ) -> dict[str, str]: ...

    def refresh(self, instance_name: str) -> dict[str, str] | None:
        """New values without user input, or None when there is nothing to refresh."""
        ...

    def revoke(self, instance_name: str, ui: Prompter) -> bool:
        """Revoke at the provider. False when there was nothing to revoke."""
        ...

    def forget(self, instance_name: str) -> None: ...

    def describe(self, instance_name: str) -> CredentialHealth | None: ...


class EnvOrPrompt:
    """Take a value from the environment when set, else ask for it (no echo)."""

    refreshable = False
    supports_revoke = False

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
        instance_name: str,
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

    def refresh(self, instance_name: str) -> dict[str, str] | None:
        return None

    def revoke(self, instance_name: str, ui: Prompter) -> bool:
        return False

    def forget(self, instance_name: str) -> None:
        return None

    def describe(self, instance_name: str) -> CredentialHealth | None:
        return None


class AtlassianOAuth:
    """Atlassian Rovo MCP: an OAuth access token kept fresh from a stored refresh token."""

    refreshable = True
    supports_revoke = True
    TOKEN_KEY = "ATLASSIAN_MCP_BEARER_TOKEN"  # noqa: S105 (an env var name)

    def __init__(
        self,
        factory: Callable[[Callable[[str], None]], oauth.OAuthClient] | None = None,
    ) -> None:
        self._factory = factory or self._default_client

    @staticmethod
    def _default_client(say: Callable[[str], None]) -> oauth.OAuthClient:
        raw = os.environ.get("ATLASSIAN_OAUTH_PORT", "")
        try:
            port = int(raw) if raw else oauth.DEFAULT_PORT
        except ValueError as error:
            raise CredentialError(
                f"ATLASSIAN_OAUTH_PORT is not a port: {raw}"
            ) from error
        return oauth.OAuthClient(oauth.StateStore(notify=say), port=port, say=say)

    def _token(self, instance_name: str, ui: Prompter) -> str:
        client = self._factory(ui.info)
        try:
            if client.has_refresh_state(instance_name):
                try:
                    return client.refresh(instance_name)
                except oauth.ReauthRequired:
                    ui.info(
                        "The stored refresh token was rejected; authorization is required."
                    )
            if not ui.interactive:
                raise CredentialError(
                    "authorization needs a browser: run "
                    f"`exoshell providers rotate {instance_name}` in a terminal"
                )
            return client.authorize(instance_name)
        except oauth.OAuthError as error:
            raise CredentialError(str(error)) from error

    def acquire(
        self,
        definition: definitions.Definition,
        instance_name: str,
        ui: Prompter,
        env: Mapping[str, str],
    ) -> Acquired:
        return Acquired({self.TOKEN_KEY: self._token(instance_name, ui)})

    def replacement(
        self,
        instance_name: str,
        slots: list[definitions.Slot],
        ui: Prompter,
        env: Mapping[str, str],
    ) -> dict[str, str]:
        return {self.TOKEN_KEY: self._token(instance_name, ui)}

    def refresh(self, instance_name: str) -> dict[str, str] | None:
        client = self._factory(lambda message: None)
        try:
            if not client.has_refresh_state(instance_name):
                return None
            return {self.TOKEN_KEY: client.refresh(instance_name)}
        except oauth.ReauthRequired as error:
            raise ReauthNeeded(str(error)) from error
        except oauth.OAuthError as error:
            raise CredentialError(str(error)) from error

    def revoke(self, instance_name: str, ui: Prompter) -> bool:
        client = self._factory(ui.info)
        try:
            return client.revoke(instance_name)
        except oauth.OAuthError as error:
            raise CredentialError(str(error)) from error

    def forget(self, instance_name: str) -> None:
        try:
            self._factory(lambda message: None).forget(instance_name)
        except oauth.OAuthError as error:
            raise CredentialError(str(error)) from error

    def describe(self, instance_name: str) -> CredentialHealth | None:
        try:
            health = self._factory(lambda message: None).health(instance_name)
        except (oauth.OAuthError, CredentialError):
            return CredentialHealth("none", "OAuth state unreadable")
        return CredentialHealth(health.state, health.detail)


_ENV_OR_PROMPT = EnvOrPrompt()
_ATLASSIAN = AtlassianOAuth()
ATLASSIAN_PROFILE = "exoshell-atlassian-mcp"


def source_for(profile_id: str) -> CredentialSource:
    """The credential source for a profile, chosen in code."""
    return _ATLASSIAN if profile_id == ATLASSIAN_PROFILE else _ENV_OR_PROMPT
