"""The only place that runs `openshell provider ...` and lists sandboxes.

Secrets reach OpenShell through the subprocess environment with
``--credential KEY``; they never appear on argv and OpenShell's output is not
passed on when it could echo them.
"""

from __future__ import annotations

import json
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml


class GatewayError(Exception):
    """An OpenShell call failed or returned something unexpected."""

    def __init__(self, message: str, output: str = "") -> None:
        super().__init__(message)
        self.output = output


class OpenShellMissing(GatewayError):
    """The `openshell` CLI is not installed on this host."""


@dataclass(frozen=True)
class Instance:
    name: str
    type: str
    credential_keys: list[str]


@dataclass(frozen=True)
class LintResult:
    ok: bool
    output: str = ""
    already_imported: bool = False


@dataclass(frozen=True)
class ImportResult:
    imported: bool
    already_imported: bool = False
    output: str = ""


def _already_exists(output: str) -> bool:
    lowered = output.lower()
    return "already exists" in lowered or "already imported" in lowered


class Gateway:
    """Thin wrapper over the OpenShell CLI (output shapes of the 0.1.12 target)."""

    def _run(self, command: list[str], **options: Any) -> subprocess.CompletedProcess:
        try:
            return subprocess.run(command, check=False, **options)  # noqa: S603
        except FileNotFoundError as error:
            if error.filename == "openshell":
                raise OpenShellMissing(
                    "'openshell' CLI not found; run this on the gateway host."
                ) from error
            raise

    def available(self) -> bool:
        try:
            self._run(
                ["openshell", "--help"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OpenShellMissing:
            return False
        return True

    def imported_profile_ids(self) -> set[str]:
        """Imported profile IDs; `profile list -o json` prints one array."""
        what = "OpenShell provider profile list"
        payload = self._json(
            ["openshell", "provider", "profile", "list", "-o", "json"], what
        )
        if not isinstance(payload, list) or not all(
            isinstance(entry, dict) and isinstance(entry.get("id"), str)
            for entry in payload
        ):
            raise GatewayError(f"unexpected response from {what}")
        return {entry["id"] for entry in payload}

    def _json(self, command: list[str], what: str) -> Any:
        result = self._run(command, stdout=subprocess.PIPE, text=True)
        if result.returncode:
            raise GatewayError(f"{what} failed (exit {result.returncode}).")
        try:
            return json.loads(result.stdout)
        except json.JSONDecodeError as error:
            raise GatewayError(f"{what} returned invalid JSON: {error}") from error

    def _listed(self, command: list[str], key: str, what: str) -> list[dict[str, Any]]:
        """Entries of a paginated list command, following every page."""
        found: list[dict[str, Any]] = []
        next_page = command
        seen_tokens: set[str] = set()
        while True:
            page = self._json(next_page, what)
            if (
                not isinstance(page, dict)
                or not isinstance(page.get(key), list)
                or not isinstance(page.get("next_page_token"), str)
            ):
                raise GatewayError(f"unexpected response from {what}")
            for entry in page[key]:
                if not isinstance(entry, dict) or not isinstance(
                    entry.get("name"), str
                ):
                    raise GatewayError(f"unexpected entry from {what}")
                found.append(entry)
            token = page["next_page_token"]
            if not token:
                return found
            if token in seen_tokens:
                raise GatewayError(f"repeated page token from {what}")
            seen_tokens.add(token)
            next_page = [*command, "--page-token", token]

    def instances(self) -> list[Instance]:
        """List provider instances, validating every entry.

        A missing ``credential_keys`` is treated as no stored credentials; a
        present one must be a list of strings.
        """
        what = "OpenShell provider list"
        found: list[Instance] = []
        for provider in self._listed(
            ["openshell", "provider", "list", "-o", "json"], "providers", what
        ):
            keys = provider.get("credential_keys", [])
            if (
                not isinstance(provider.get("type"), str)
                or not isinstance(keys, list)
                or not all(isinstance(key, str) for key in keys)
            ):
                raise GatewayError(f"unexpected entry from {what}")
            found.append(Instance(provider["name"], provider["type"], list(keys)))
        return found

    def sandboxes(self, selector: str) -> list[str]:
        """Names of the sandboxes matching a label selector."""
        command = ["openshell", "sandbox", "list", "--selector", selector]
        entries = self._listed(
            [*command, "-o", "json"], "sandboxes", "OpenShell sandbox list"
        )
        return [entry["name"] for entry in entries]

    def export_profile(self, profile_id: str) -> dict[str, Any]:
        result = self._run(
            ["openshell", "provider", "profile", "export", profile_id, "-o", "yaml"],
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            raise GatewayError(
                f"could not export {profile_id}", result.stderr or result.stdout
            )
        loaded = yaml.safe_load(result.stdout)
        if not isinstance(loaded, dict):
            raise GatewayError(f"could not export {profile_id}")
        return loaded

    def lint(self, path: Path) -> LintResult:
        """Lint a profile file. An already-imported ID is not a failure."""
        result = self._run(
            ["openshell", "provider", "profile", "lint", "-f", str(path)],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        if result.returncode == 0:
            return LintResult(True)
        return LintResult(
            _already_exists(result.stdout),
            result.stdout,
            _already_exists(result.stdout),
        )

    def import_profile(self, path: Path) -> ImportResult:
        result = self._run(
            ["openshell", "provider", "profile", "import", "-f", str(path)],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        if result.returncode == 0:
            return ImportResult(True, output=result.stdout)
        return ImportResult(False, _already_exists(result.stdout), result.stdout)

    def update_profile(self, profile_id: str, path: Path) -> str:
        """Update an imported profile from a file; returns OpenShell's output."""
        result = self._run(
            ["openshell", "provider", "profile", "update", profile_id, "-f", str(path)],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        if result.returncode != 0:
            raise GatewayError(f"update failed for {profile_id}", result.stdout)
        return result.stdout

    def create(
        self,
        name: str,
        profile_id: str,
        secrets: dict[str, str],
    ) -> None:
        command = [
            "openshell",
            "provider",
            "create",
            "--name",
            name,
            "--type",
            profile_id,
        ]
        for key in sorted(secrets):
            command.extend(("--credential", key))
        self._run_with_secrets(
            command, secrets, f"OpenShell provider create failed for {name}"
        )

    def set_credentials(self, name: str, secrets: dict[str, str]) -> None:
        command = ["openshell", "provider", "update", name]
        for key in secrets:
            command.extend(("--credential", key))
        self._run_with_secrets(command, secrets, f"OpenShell update failed for {name}")

    def delete(self, name: str) -> None:
        result = self._run(
            ["openshell", "provider", "delete", name],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if result.returncode:
            raise GatewayError(
                f"OpenShell provider delete failed for {name} (exit {result.returncode})."
            )

    def _run_with_secrets(
        self, command: list[str], secrets: dict[str, str], failure: str
    ) -> None:
        result = self._run(
            command,
            env={**os.environ, **secrets},
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if result.returncode:
            raise GatewayError(f"{failure} (exit {result.returncode}).")
