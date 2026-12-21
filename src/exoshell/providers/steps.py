"""Reusable provider steps shared by the commands (precursor of the flows)."""

from __future__ import annotations

from pathlib import Path

from exoshell.providers.gateway import Gateway
from exoshell.providers.ui import Prompter


def lint_profile(gateway: Gateway, ui: Prompter, path: Path) -> bool:
    """Lint a profile file; an already-imported ID is expected and not a failure."""
    result = gateway.lint(path)
    if result.ok and not result.output:
        return True
    if result.output:
        ui.info(result.output.rstrip("\n"))
    if result.already_imported:
        ui.info("note: lint reports an already-imported ID (continuing)")
        return True
    ui.warn(f"lint failed for {path.name}")
    return False


def import_profile(gateway: Gateway, ui: Prompter, profile_id: str, path: Path) -> bool:
    """Import a profile; False when it failed or was already imported."""
    result = gateway.import_profile(path)
    if result.imported:
        if result.output.strip():
            ui.info(result.output.rstrip("\n"))
        ui.info(f"Imported profile {profile_id}.")
        return True
    if result.output:
        ui.info(result.output.rstrip("\n"))
    if result.already_imported:
        ui.info(f"note: {profile_id} is already imported (skipping)")
    else:
        ui.warn(f"error: import failed for {profile_id}")
    return False
