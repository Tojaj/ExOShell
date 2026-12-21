"""The only place that runs `openshell provider ...`.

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


def _json_items(payload: Any) -> list[Any]:
    if isinstance(payload, dict):
        for key in ("profiles", "items", "data"):
            if isinstance(payload.get(key), list):
                return payload[key]
        # Some CLIs return {"<id>": {...}} mappings.
        return list(payload.values())
    return payload if isinstance(payload, list) else []


class Gateway:
    """Thin wrapper over the OpenShell CLI for provider operations."""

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
        """Imported profile IDs from `profile list -o json`, else the text table."""
        result = self._run(
            ["openshell", "provider", "profile", "list", "-o", "json"],
            capture_output=True,
            text=True,
        )
        if result.returncode == 0:
            try:
                payload = json.loads(result.stdout)
            except json.JSONDecodeError:
                pass
            else:
                ids: set[str] = set()
                for entry in _json_items(payload):
                    if isinstance(entry, str):
                        ids.add(entry)
                    elif isinstance(entry, dict):
                        for key in ("id", "name", "profile_id"):
                            if isinstance(entry.get(key), str):
                                ids.add(entry[key])
                                break
                return ids
        # Text-table fallback: first column after the header line.
        result = self._run(
            ["openshell", "provider", "profile", "list"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
        )
        if result.returncode != 0:
            raise GatewayError(
                f"OpenShell provider profile list failed (exit {result.returncode})."
            )
        return {
            parts[0]
            for line in result.stdout.splitlines()[1:]
            if (parts := line.split())
        }

    def instances(self) -> list[Instance]:
        """List provider instances, following pages and validating every entry.

        A missing ``credential_keys`` is treated as no stored credentials; a
        present one must be a list of strings.
        """
        found: list[Instance] = []
        command = ["openshell", "provider", "list", "-o", "json"]
        next_page = command
        seen_tokens: set[str] = set()
        while True:
            # The page token is an argument to the OpenShell provider list command.
            result = self._run(next_page, stdout=subprocess.PIPE, text=True)
            if result.returncode:
                raise GatewayError(
                    f"OpenShell provider list failed (exit {result.returncode})."
                )
            try:
                page = json.loads(result.stdout)
            except json.JSONDecodeError as error:
                raise GatewayError(
                    f"OpenShell provider list returned invalid JSON: {error}"
                ) from error
            if (
                not isinstance(page, dict)
                or not isinstance(page.get("providers"), list)
                or not isinstance(page.get("next_page_token"), str)
            ):
                raise GatewayError("unexpected response from OpenShell provider list")
            for provider in page["providers"]:
                keys = (
                    provider.get("credential_keys", [])
                    if isinstance(provider, dict)
                    else None
                )
                if (
                    not isinstance(provider, dict)
                    or not all(
                        isinstance(provider.get(key), str) for key in ("name", "type")
                    )
                    or not isinstance(keys, list)
                    or not all(isinstance(key, str) for key in keys)
                ):
                    raise GatewayError("unexpected provider entry from OpenShell")
                found.append(Instance(provider["name"], provider["type"], list(keys)))
            token = page["next_page_token"]
            if not token:
                return found
            if token in seen_tokens:
                raise GatewayError("repeated page token from OpenShell provider list")
            seen_tokens.add(token)
            next_page = [*command, "--page-token", token]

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
        *,
        from_existing: bool = False,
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
        if from_existing:
            command.append("--from-existing")
        else:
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
