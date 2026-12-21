"""Keep tests away from the real per-user state and gateway configuration."""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def isolated_state_home(tmp_path_factory, monkeypatch):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path_factory.mktemp("state")))


@pytest.fixture(autouse=True)
def isolated_gateway_config(tmp_path_factory, monkeypatch):
    """Keep doctor and update from reading the real OpenShell gateway config."""
    missing = tmp_path_factory.mktemp("gateway") / "gateway.toml"
    monkeypatch.setenv("OPENSHELL_GATEWAY_CONFIG", str(missing))
    monkeypatch.setenv("OPENSHELL_GATEWAY_CONFIG_DIR", "")
