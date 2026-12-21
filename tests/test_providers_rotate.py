# ruff: noqa: S106
from __future__ import annotations

import getpass
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from support import ROOT, FakePrompter

from exoshell.providers import definitions, flows
from exoshell.providers.gateway import GatewayError, Instance

FAKE_OPENSHELL = """#!/usr/bin/env python3
import json
import os
import sys

args = sys.argv[1:]
with open("commands.jsonl", "a", encoding="utf-8") as log:
    print(json.dumps(args), file=log)

github = dict(name="work-forge", type="exoshell-github-cli",
              credential_keys=["GH_TOKEN", "GITHUB_TOKEN"])
registry = dict(name="public-packages", type="exoshell-pypi-packages-ro",
                credential_keys=[])
workspace = dict(name="mail", type="exoshell-gws-cli",
                 credential_keys=["GWS_CLIENT_ID", "GWS_CLIENT_SECRET", "GWS_REFRESH_TOKEN"])
other = dict(name="unbundled", type="custom",
             credential_keys=["CUSTOM_CLIENT_ID", "CUSTOM_TOKEN"],
             config_keys=["CUSTOM_ENDPOINT"])
public = dict(name="unbundled-public", type="custom", credential_keys=[])
if args == ["provider", "list", "-o", "json"]:
    print(json.dumps(dict(providers=[registry, other, public], next_page_token="more")))
elif args == ["provider", "list", "-o", "json", "--page-token", "more"]:
    print(json.dumps(dict(providers=[github, workspace], next_page_token="")))
elif args[:3] == ["provider", "update", "work-forge"]:
    assert os.environ["GH_TOKEN"] == os.environ["GITHUB_TOKEN"] == "fake=github token"
    print(os.environ["GH_TOKEN"])
    print(os.environ["GITHUB_TOKEN"], file=sys.stderr)
    sys.exit(int(os.environ.get("TEST_UPDATE_EXIT", "0")))
elif args[:3] == ["provider", "update", "mail"]:
    assert os.environ["GWS_REFRESH_TOKEN"] == "fake-refresh-token"
    assert not {"GWS_CLIENT_ID", "GWS_CLIENT_SECRET", "GH_TOKEN", "GITHUB_TOKEN"} & os.environ.keys()
elif args[:3] == ["provider", "update", "unbundled"]:
    assert os.environ["CUSTOM_TOKEN"] == "fake-custom-token"
    assert "CUSTOM_CLIENT_ID" not in os.environ
    print(os.environ["CUSTOM_TOKEN"])
else:
    sys.exit(99)
"""


GITHUB = {
    "id": "exoshell-github-cli",
    "credentials": [
        {
            "name": "token",
            "description": "GitHub token",
            "env_vars": ["GITHUB_TOKEN", "GH_TOKEN"],
        }
    ],
}
GWS = {
    "id": "exoshell-gws-cli",
    "credentials": [
        {"name": "id", "description": "Client ID", "env_vars": ["GWS_CLIENT_ID"]},
        {
            "name": "rt",
            "description": "Refresh token",
            "env_vars": ["GWS_REFRESH_TOKEN"],
        },
    ],
}
DEFS = {
    p["id"]: definitions.Definition(Path(f"{p['id']}.yaml"), p) for p in (GITHUB, GWS)
}


class FakeGateway:
    def __init__(self, fail: bool = False) -> None:
        self.updates: list = []
        self.fail = fail
        self.listed = [
            Instance("work-forge", "exoshell-github-cli", ["GH_TOKEN", "GITHUB_TOKEN"]),
            Instance(
                "mail", "exoshell-gws-cli", ["GWS_CLIENT_ID", "GWS_REFRESH_TOKEN"]
            ),
            Instance("public", "exoshell-pypi-ro", []),
            Instance("unbundled", "custom", ["CUSTOM_CLIENT_ID", "CUSTOM_TOKEN"]),
        ]

    def instances(self):
        return self.listed

    def set_credentials(self, name, secrets):
        if self.fail:
            raise GatewayError(f"OpenShell update failed for {name} (exit 7).")
        self.updates.append((name, dict(secrets)))


class RotateFlowTests(unittest.TestCase):
    def test_menu_rotates_aliases_and_a_single_credential(self) -> None:
        gateway = FakeGateway()
        # Menu lists instances with stored credentials, sorted by name:
        # mail, unbundled, work-forge. Choose work-forge, then mail, then finish.
        ui = FakePrompter(
            [2, True, 0, True, None], secrets=["fake=github token", "", "rt"]
        )
        result = flows.rotate(gateway, ui, DEFS, [], env={})
        self.assertEqual(result.done, ["work-forge", "mail"])
        self.assertEqual(
            gateway.updates,
            [
                (
                    "work-forge",
                    {
                        "GITHUB_TOKEN": "fake=github token",
                        "GH_TOKEN": "fake=github token",
                    },
                ),
                ("mail", {"GWS_REFRESH_TOKEN": "rt"}),
            ],
        )
        self.assertIn(
            "mail (exoshell-gws-cli), unbundled (custom), work-forge", ui.asked[0]
        )
        self.assertNotIn("public", ui.asked[0])
        self.assertIn("Save replacements for mail (GWS_REFRESH_TOKEN)", ui.asked)

    def test_custom_instances_use_their_stored_keys(self) -> None:
        gateway = FakeGateway()
        ui = FakePrompter([True], secrets=["", "tok"])
        result = flows.rotate(gateway, ui, DEFS, ["unbundled"], env={})
        self.assertEqual(gateway.updates, [("unbundled", {"CUSTOM_TOKEN": "tok"})])
        self.assertEqual(result.done, ["unbundled"])
        self.assertEqual(
            ui.asked[:2],
            ["CUSTOM_CLIENT_ID [CUSTOM_CLIENT_ID]", "CUSTOM_TOKEN [CUSTOM_TOKEN]"],
        )

    def test_declining_and_empty_input_write_nothing(self) -> None:
        gateway = FakeGateway()
        result = flows.rotate(
            gateway, FakePrompter([False], secrets=["x"]), DEFS, ["work-forge"], env={}
        )
        self.assertEqual((gateway.updates, result.skipped[0][0]), ([], "work-forge"))
        ui = FakePrompter([], secrets=[""])
        result = flows.rotate(gateway, ui, DEFS, ["work-forge"], env={})
        self.assertIn("No replacements entered.", ui.messages)
        self.assertEqual(gateway.updates, [])
        self.assertTrue(result.ok)

    def test_failed_update_is_reported_without_the_secret(self) -> None:
        gateway = FakeGateway(fail=True)
        ui = FakePrompter([True], secrets=["secret-value"])
        result = flows.rotate(gateway, ui, DEFS, ["work-forge"], env={})
        self.assertFalse(result.ok)
        self.assertIn("exit 7", " ".join(ui.messages))
        self.assertNotIn("secret-value", " ".join(ui.messages))

    def test_unknown_and_credential_free_names(self) -> None:
        ui = FakePrompter([])
        result = flows.rotate(FakeGateway(), ui, DEFS, ["nope", "public"], env={})
        self.assertEqual(result.failed, [("nope", "no such provider instance")])
        self.assertEqual(result.skipped, [("public", "no stored credentials")])

    def test_environment_values_are_offered_and_used_with_yes(self) -> None:
        gateway = FakeGateway()
        ui = FakePrompter([True, True])  # env offer, then the save confirmation
        result = flows.rotate(
            gateway, ui, DEFS, ["work-forge"], env={"GH_TOKEN": "new"}, assume_yes=True
        )
        self.assertEqual(result.done, ["work-forge"])
        self.assertEqual(
            gateway.updates[0][1], {"GITHUB_TOKEN": "new", "GH_TOKEN": "new"}
        )

    def test_yes_without_environment_values_fails_that_instance(self) -> None:
        from exoshell.providers.ui import AssumeYesPrompter

        gateway = FakeGateway()
        result = flows.rotate(
            gateway,
            AssumeYesPrompter(),
            DEFS,
            ["work-forge", "mail"],
            env={"GWS_REFRESH_TOKEN": "rt"},
            assume_yes=True,
        )
        self.assertEqual(result.done, ["mail"])
        self.assertEqual(
            result.failed,
            [
                (
                    "work-forge",
                    "no value in the environment for GITHUB_TOKEN or GH_TOKEN",
                )
            ],
        )
        # Only the slot with a value changes; the other stays as stored.
        self.assertEqual(gateway.updates, [("mail", {"GWS_REFRESH_TOKEN": "rt"})])

    def test_menu_without_candidates_and_echo_failure(self) -> None:
        gateway = FakeGateway()
        gateway.listed = [Instance("public", "exoshell-pypi-ro", [])]
        ui = FakePrompter([])
        flows.rotate(gateway, ui, DEFS, [], env={})
        self.assertIn("No provider instances with stored credentials.", ui.messages)
        ui = FakePrompter([])
        ui.secret = mock.Mock(side_effect=getpass.GetPassWarning("echo"))
        result = flows.rotate(FakeGateway(), ui, DEFS, ["work-forge"], env={})
        self.assertIn("terminal echo", result.failed[0][1])


class RotateCommandTests(unittest.TestCase):
    def run_rotate(self, *arguments: str, stdin=subprocess.DEVNULL, **environment):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        directory = Path(temporary.name)
        cli = directory / "openshell"
        cli.write_text(FAKE_OPENSHELL, encoding="utf-8")
        cli.chmod(0o755)
        base = {
            k: v
            for k, v in os.environ.items()
            if k not in {"GH_TOKEN", "GITHUB_TOKEN", "GWS_REFRESH_TOKEN"}
        }
        env = {
            **base,
            "PATH": f"{directory}:{os.environ['PATH']}",
            "PYTHONPATH": str(ROOT / "src"),
            **environment,
        }
        self.directory = directory
        return subprocess.run(
            [sys.executable, "-m", "exoshell", "providers", "rotate", *arguments],
            cwd=directory,
            env=env,
            stdin=stdin,
            capture_output=True,
            text=True,
            check=False,
        )

    def commands(self) -> list[list[str]]:
        return [
            json.loads(line)
            for line in (self.directory / "commands.jsonl").read_text().splitlines()
        ]

    def test_requires_a_terminal_or_yes(self) -> None:
        result = self.run_rotate("work-forge")
        self.assertEqual(result.returncode, 1)
        self.assertIn("run from a terminal or pass --yes", result.stderr)

    def test_yes_needs_instance_names(self) -> None:
        result = self.run_rotate("--yes")
        self.assertEqual(result.returncode, 2)
        self.assertIn("needs provider instance names", result.stderr)

    def test_yes_updates_both_aliases_from_the_environment(self) -> None:
        result = self.run_rotate("-y", "work-forge", GH_TOKEN="fake=github token")
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        # The fake asserts both aliases hold the value; secrets are never printed.
        self.assertNotIn("fake=github token", result.stdout + result.stderr)
        self.assertIn("rotated: 1; skipped: 0; failed: 0", result.stdout)
        self.assertEqual(
            self.commands()[-1],
            [
                "provider",
                "update",
                "work-forge",
                "--credential",
                "GITHUB_TOKEN",
                "--credential",
                "GH_TOKEN",
            ],
        )

    def test_yes_with_failed_update_exits_one_without_the_secret(self) -> None:
        result = self.run_rotate(
            "-y",
            "work-forge",
            GH_TOKEN="fake=github token",
            TEST_UPDATE_EXIT="7",
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("exit 7", result.stderr)
        self.assertNotIn("fake=github token", result.stdout + result.stderr)

    def test_yes_rotates_a_single_workspace_credential(self) -> None:
        result = self.run_rotate("-y", "mail", GWS_REFRESH_TOKEN="fake-refresh-token")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            self.commands()[-1],
            ["provider", "update", "mail", "--credential", "GWS_REFRESH_TOKEN"],
        )

    def test_missing_openshell_is_reported(self) -> None:
        result = subprocess.run(
            [sys.executable, "-m", "exoshell", "providers", "rotate", "-y", "x"],
            env={"PATH": "/nonexistent", "PYTHONPATH": str(ROOT / "src")},
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("not found", result.stderr)


class RotateMainErrorTests(unittest.TestCase):
    def test_error_paths_exit_one(self) -> None:
        import io
        from contextlib import redirect_stderr

        from exoshell.commands import providers_rotate

        for error, text in (
            (EOFError(), "interrupted"),
            (getpass.GetPassWarning("echo"), "terminal echo"),
            (GatewayError("boom"), "boom"),
        ):
            err = io.StringIO()
            with (
                self.subTest(error=error),
                mock.patch.object(providers_rotate.flows, "rotate", side_effect=error),
                mock.patch.object(
                    providers_rotate,
                    "Gateway",
                    return_value=mock.Mock(available=lambda: True),
                ),
                mock.patch.object(
                    providers_rotate.definitions, "load_profiles", return_value={}
                ),
                redirect_stderr(err),
            ):
                self.assertEqual(providers_rotate.main(["-y", "x"]), 1)
            self.assertIn(text, err.getvalue())


if __name__ == "__main__":
    unittest.main()
