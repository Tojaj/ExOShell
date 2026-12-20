"""Shared paths and loaders for the test suite (not a test module)."""

from __future__ import annotations

import importlib.util
import runpy
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
IMAGE = ROOT / "sandboxes/exoshell-base"
IMAGE_HELPER = IMAGE / "exoshell-agent"
POLICY_FILE = ROOT / "policies/policy.yaml"


def load_module(name: str, path: Path) -> ModuleType:
    """Import a script once under an explicit, collision-free module name."""
    if name in sys.modules:
        return sys.modules[name]
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def load_launcher() -> ModuleType:
    return load_module("exoshell_agent", ROOT / "scripts/exoshell_agent.py")


def load_policy_overlay_apply() -> ModuleType:
    return load_module("policy_overlay_apply", ROOT / "policy-overlays/apply.py")


def load_image_helper() -> dict[str, Any]:
    """Return a fresh namespace of the extensionless image startup helper."""
    return runpy.run_path(str(IMAGE_HELPER))
