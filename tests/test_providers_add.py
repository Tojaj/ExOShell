from __future__ import annotations

import getpass
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

import yaml
from support import ROOT

from exoshell.providers import definitions, flows
from exoshell.providers.gateway import (
    GatewayError,
    ImportResult,
    Instance,
    LintResult,
    OpenShellMissing,
)

FAKE_OPENSHELL = textwrap.dedent(f"""\
    #!{sys.executable}
    import json, os, sys
    import yaml

    state_path = os.environ["FAKE_STATE"]
    with open(state_path) as stream:
        state = json.load(stream)
    arguments = sys.argv[1:]
    state["calls"].append(arguments)
    code = 0
    if arguments == ["--help"]:
        pass
    elif arguments == ["provider", "profile", "list", "-o", "json"]:
        print(json.dumps({{"profiles": [{{"id": i}} for i in state["imported"]]}}))
    elif arguments[:3] == ["provider", "profile", "lint"]:
        pass
    elif arguments[:3] == ["provider", "profile", "import"]:
        with open(arguments[-1]) as stream:
            state["imported"].append(yaml.safe_load(stream)["id"])
    elif arguments[:4] == ["provider", "list", "-o", "json"]:
        print(json.dumps({{"providers": state["providers"], "next_page_token": ""}}))
    elif arguments[:2] == ["provider", "create"]:
        name = arguments[arguments.index("--name") + 1]
        kind = arguments[arguments.index("--type") + 1]
        state["providers"].append({{"name": name, "type": kind}})
        state["created"].append({{
            "arguments": arguments,
            "environment": {{
                key: os.environ.get(key) for key in state["watched_environment"]
            }},
        }})
    else:
        code = 99
    with open(state_path, "w") as stream:
        json.dump(state, stream)
    sys.exit(code)
""")

PROFILES = {
    "free.yaml": {"id": "exoshell-free-ro"},
    "cred.yaml": {
        "id": "exoshell-cred-cli",
        "credentials": [
            {"name": "api_key", "env_vars": ["CRED_KEY", "CRED_KEY_ALIAS"]},
        ],
    },
    "disco.yaml": {
        "id": "exoshell-disco",
        "discovery": {"credentials": ["disco-token"]},
    },
}


class AddCommandTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.profiles = self.directory / "profiles"
        self.profiles.mkdir()
        for name, profile in PROFILES.items():
            (self.profiles / name).write_text(yaml.safe_dump(profile))
        binary = self.directory / "bin/openshell"
        binary.parent.mkdir()
        binary.write_text(FAKE_OPENSHELL)
        binary.chmod(0o755)
        self.state_path = self.directory / "state.json"
        self.write_state(imported=[], providers=[])

    def write_state(self, *, imported, providers) -> None:
        self.state_path.write_text(
            json.dumps(
                {
                    "imported": imported,
                    "providers": providers,
                    "calls": [],
                    "created": [],
                    "watched_environment": [
                        "CRED_KEY",
                        "CRED_KEY_ALIAS",
                        "disco_token",
                    ],
                }
            )
        )

    @property
    def state(self) -> dict:
        return json.loads(self.state_path.read_text())

    def run_add(self, *arguments: str, stdin=subprocess.DEVNULL, **environment):
        base = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith(("CRED_", "disco_"))
        }
        return subprocess.run(
            [
                sys.executable,
                "-m",
                "exoshell",
                "providers",
                "add",
                "--profile-dir",
                str(self.profiles),
            ]
            + list(arguments),
            check=False,
            stdin=stdin,
            capture_output=True,
            text=True,
            env={
                **base,
                "PATH": f"{self.directory / 'bin'}:{os.environ['PATH']}",
                "FAKE_STATE": str(self.state_path),
                "PYTHONPATH": str(ROOT / "src"),
                **environment,
            },
        )

    def created(self) -> dict:
        return {
            e["arguments"][e["arguments"].index("--type") + 1]: e
            for e in self.state["created"]
        }

    def test_requires_a_terminal_or_yes(self) -> None:
        result = self.run_add("exoshell-free-ro")
        self.assertEqual(result.returncode, 1)
        self.assertIn("pass --yes", result.stderr)
        self.assertEqual(self.state["calls"], [])

    def test_yes_needs_profile_ids_and_name_needs_one(self) -> None:
        result = self.run_add("--yes")
        self.assertEqual(result.returncode, 2)
        self.assertIn("needs profile IDs", result.stderr)
        result = self.run_add(
            "--yes", "--name", "x", "exoshell-free-ro", "exoshell-disco"
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("exactly one profile ID", result.stderr)

    def test_yes_lints_imports_and_creates_without_credentials(self) -> None:
        result = self.run_add("--yes", "exoshell-free-ro")
        self.assertEqual(result.returncode, 0, result.stderr)
        actions = [
            c[2] for c in self.state["calls"] if c[:2] == ["provider", "profile"]
        ]
        self.assertEqual(actions, ["list", "lint", "import"])
        self.assertEqual(
            self.created()["exoshell-free-ro"]["arguments"],
            [
                "provider",
                "create",
                "--name",
                "exoshell-free-ro",
                "--type",
                "exoshell-free-ro",
            ],
        )
        self.assertIn("added: 1; skipped: 0; failed: 0", result.stdout)

    def test_yes_passes_environment_values_to_every_alias(self) -> None:
        result = self.run_add(
            "--yes",
            "exoshell-cred-cli",
            "exoshell-disco",
            CRED_KEY="secret-value",
            disco_token="discovered-value",  # noqa: S106
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("secret-value", result.stdout + result.stderr)
        created = self.created()
        self.assertEqual(
            created["exoshell-cred-cli"]["arguments"],
            [
                "provider",
                "create",
                "--name",
                "exoshell-cred",
                "--type",
                "exoshell-cred-cli",
            ]
            + ["--credential", "CRED_KEY", "--credential", "CRED_KEY_ALIAS"],
        )
        environment = created["exoshell-cred-cli"]["environment"]
        self.assertEqual(environment["CRED_KEY"], "secret-value")
        self.assertEqual(environment["CRED_KEY_ALIAS"], "secret-value")
        self.assertEqual(
            created["exoshell-disco"]["arguments"][-1:], ["--from-existing"]
        )
        self.assertEqual(
            created["exoshell-disco"]["environment"]["disco_token"], "discovered-value"
        )

    def test_yes_without_required_credentials_fails_that_item_only(self) -> None:
        result = self.run_add("--yes", "exoshell-cred-cli", "exoshell-free-ro")
        self.assertEqual(result.returncode, 1)
        self.assertIn("exoshell-cred-cli: missing required credentials", result.stderr)
        self.assertIn("CRED_KEY or CRED_KEY_ALIAS", result.stderr)
        self.assertEqual(list(self.created()), ["exoshell-free-ro"])
        self.assertIn("failed: 1", result.stdout)

    def test_yes_skips_profiles_that_already_have_an_instance(self) -> None:
        self.write_state(
            imported=["exoshell-free-ro"],
            providers=[{"name": "registry", "type": "exoshell-free-ro"}],
        )
        result = self.run_add("--yes", "exoshell-free-ro")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("already has instance(s): registry", result.stdout)
        self.assertEqual(self.state["created"], [])
        # An explicit new name creates another instance.
        result = self.run_add("--yes", "--name", "second", "exoshell-free-ro")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(self.state["created"]), 1)
        self.assertIn("second", self.state["created"][0]["arguments"])

    def test_already_imported_profiles_are_not_imported_again(self) -> None:
        self.write_state(imported=["exoshell-free-ro"], providers=[])
        result = self.run_add("--yes", "exoshell-free-ro")
        self.assertEqual(result.returncode, 0, result.stderr)
        actions = [
            c[2] for c in self.state["calls"] if c[:2] == ["provider", "profile"]
        ]
        self.assertEqual(actions, ["list"])

    def test_unknown_profile_and_taken_name_fail(self) -> None:
        self.write_state(imported=[], providers=[{"name": "taken", "type": "other"}])
        result = self.run_add("--yes", "--name", "taken", "exoshell-free-ro")
        self.assertEqual(result.returncode, 1)
        self.assertIn("a provider named taken already exists", result.stderr)
        result = self.run_add("--yes", "unknown-profile")
        self.assertEqual(result.returncode, 1)
        self.assertIn("no local definition", result.stderr)


class FakePrompter:
    """Scripted answers for flow tests; records what was asked."""

    def __init__(self, answers: list, secrets: list | None = None) -> None:
        self.answers = list(answers)
        self.secrets = list(secrets or [])
        self.asked: list[str] = []
        self.messages: list[str] = []

    def info(self, message: str) -> None:
        self.messages.append(message)

    warn = info

    def confirm(self, question: str, default: bool = False) -> bool:
        self.asked.append(question)
        answer = self.answers.pop(0)
        return default if answer is None else answer

    def choose(self, title: str, options: list[str]) -> int | None:
        self.asked.append(title + ": " + ", ".join(options))
        return self.answers.pop(0)

    def text(self, prompt: str) -> str:
        self.asked.append(prompt)
        return self.answers.pop(0)

    def secret(self, label: str) -> str:
        self.asked.append(label)
        return self.secrets.pop(0)


class FakeGateway:
    def __init__(self, imported=(), instances=()) -> None:
        self.imported = set(imported)
        self._instances = list(instances)
        self.created: list = []

    def imported_profile_ids(self):
        return set(self.imported)

    def instances(self):
        return self._instances

    def lint(self, path):
        return LintResult(True)

    def import_profile(self, path):
        self.imported.add(yaml.safe_load(path.read_text())["id"])
        return ImportResult(True)

    def create(self, name, profile_id, secrets, *, from_existing=False):
        self.created.append((name, profile_id, dict(secrets), from_existing))


def definitions_for(*names: str) -> dict:
    return {
        profile["id"]: definitions.Definition(Path(f"{profile['id']}.yaml"), profile)
        for file, profile in PROFILES.items()
        if profile["id"] in names or not names
    }


class AddFlowTests(unittest.TestCase):
    def test_menu_offers_profiles_without_instances_and_prompts_for_secrets(
        self,
    ) -> None:
        gateway = FakeGateway(imported=["exoshell-cred-cli"])
        ui = FakePrompter(
            # menu choice, instance name, confirm create, then Enter to finish
            [0, "", True, None],
            secrets=["typed-secret"],
        )
        result = flows.add(
            gateway,
            ui,
            definitions_for("exoshell-cred-cli", "exoshell-free-ro"),
            [],
            env={},
        )
        self.assertEqual(result.done, ["exoshell-cred"])
        self.assertEqual(
            gateway.created,
            [
                (
                    "exoshell-cred",
                    "exoshell-cred-cli",
                    {"CRED_KEY": "typed-secret", "CRED_KEY_ALIAS": "typed-secret"},
                    False,
                )
            ],
        )
        self.assertIn(
            "Profiles without an instance: exoshell-cred-cli, exoshell-free-ro",
            ui.asked[0],
        )

    def test_environment_value_is_offered_and_can_be_declined(self) -> None:
        gateway = FakeGateway(imported=["exoshell-cred-cli"])
        ui = FakePrompter(["", False, True], secrets=["typed"])
        result = flows.add(
            gateway,
            ui,
            definitions_for("exoshell-cred-cli"),
            ["exoshell-cred-cli"],
            env={"CRED_KEY": "from-env"},
        )
        self.assertEqual(result.done, ["exoshell-cred"])
        self.assertEqual(gateway.created[0][2]["CRED_KEY"], "typed")
        self.assertTrue(
            any("Use $CRED_KEY from the environment" in q for q in ui.asked)
        )

    def test_missing_required_credentials_can_be_confirmed_or_declined(self) -> None:
        for answers, created in ((["", True, True], 1), (["", False], 0)):
            with self.subTest(answers=answers):
                gateway = FakeGateway(imported=["exoshell-cred-cli"])
                ui = FakePrompter(answers, secrets=[""])
                result = flows.add(
                    gateway,
                    ui,
                    definitions_for("exoshell-cred-cli"),
                    ["exoshell-cred-cli"],
                    env={},
                )
                self.assertEqual(len(gateway.created), created)
                self.assertEqual(bool(result.skipped), not created)

    def test_optional_only_profile_asks_before_creating_without_credentials(
        self,
    ) -> None:
        profile = {
            "id": "exoshell-opt",
            "credentials": [{"name": "k", "env_vars": ["K"], "required": False}],
        }
        defs = {"exoshell-opt": definitions.Definition(Path("o.yaml"), profile)}
        for answer, created in ((True, 1), (False, 0)):
            gateway = FakeGateway(imported=["exoshell-opt"])
            ui = FakePrompter(["", answer, True], secrets=[""])
            flows.add(gateway, ui, defs, ["exoshell-opt"], env={})
            self.assertEqual(len(gateway.created), created)

    def test_declining_the_final_confirmation_skips(self) -> None:
        gateway = FakeGateway(imported=["exoshell-free-ro"])
        ui = FakePrompter(["", False])
        result = flows.add(
            gateway,
            ui,
            definitions_for("exoshell-free-ro"),
            ["exoshell-free-ro"],
            env={},
        )
        self.assertEqual(
            (gateway.created, result.skipped[0][0]), ([], "exoshell-free-ro")
        )

    def test_menu_with_nothing_left_and_existing_instances(self) -> None:
        gateway = FakeGateway(
            imported=["exoshell-free-ro"],
            instances=[Instance("registry", "exoshell-free-ro", [])],
        )
        ui = FakePrompter([])
        result = flows.add(gateway, ui, definitions_for("exoshell-free-ro"), [], env={})
        self.assertTrue(result.ok)
        self.assertIn("Every local profile already has an instance.", ui.messages)
        ui = FakePrompter(["", True])
        flows.add(
            gateway,
            ui,
            definitions_for("exoshell-free-ro"),
            ["exoshell-free-ro"],
            env={},
        )
        self.assertIn(
            "Existing instance(s) for exoshell-free-ro: registry", ui.messages
        )
        self.assertEqual(gateway.created[0][0], "exoshell-free-ro")

    def test_gateway_failures_fail_the_item(self) -> None:
        gateway = FakeGateway(imported=["exoshell-free-ro"])
        gateway.create = mock.Mock(side_effect=GatewayError("create failed"))
        result = flows.add(
            gateway,
            FakePrompter(["", True]),
            definitions_for("exoshell-free-ro"),
            ["exoshell-free-ro"],
            env={},
        )
        self.assertEqual(result.failed, [("exoshell-free-ro", "create failed")])

    def test_lint_and_import_failures_stop_before_creating(self) -> None:
        gateway = FakeGateway()
        gateway.lint = mock.Mock(return_value=LintResult(False, "bad"))
        result = flows.add(
            gateway,
            FakePrompter([]),
            definitions_for("exoshell-free-ro"),
            ["exoshell-free-ro"],
            assume_yes=True,
            env={},
        )
        self.assertEqual(result.failed, [("exoshell-free-ro", "lint failed")])
        gateway = FakeGateway()
        gateway.import_profile = mock.Mock(
            return_value=ImportResult(False, False, "bad")
        )
        result = flows.add(
            gateway,
            FakePrompter([]),
            definitions_for("exoshell-free-ro"),
            ["exoshell-free-ro"],
            assume_yes=True,
            env={},
        )
        self.assertEqual(result.failed, [("exoshell-free-ro", "import failed")])
        # Imported by someone else in the meantime counts as imported.
        gateway = FakeGateway()
        gateway.import_profile = mock.Mock(
            side_effect=lambda path: (
                gateway.imported.add("exoshell-free-ro") or ImportResult(False, True)
            )
        )
        result = flows.add(
            gateway,
            FakePrompter([True]),
            definitions_for("exoshell-free-ro"),
            ["exoshell-free-ro"],
            assume_yes=True,
            env={},
        )
        self.assertTrue(result.ok)

    def test_terminal_echo_failure_fails_the_item(self) -> None:
        gateway = FakeGateway(imported=["exoshell-cred-cli"])
        ui = FakePrompter([""])
        ui.secret = mock.Mock(side_effect=getpass.GetPassWarning("echo"))
        result = flows.add(
            gateway,
            ui,
            definitions_for("exoshell-cred-cli"),
            ["exoshell-cred-cli"],
            env={},
        )
        self.assertIn("terminal echo", result.failed[0][1])

    def test_result_summary(self) -> None:
        result = flows.Result(["a"], [("b", "x")], [])
        self.assertEqual(result.summary("added"), "added: 1; skipped: 1; failed: 0")


class AddMainErrorTests(unittest.TestCase):
    def run_main(self, *argv: str, gateway=None, flow=None, load=None):
        import io
        from contextlib import redirect_stderr, redirect_stdout

        from exoshell.commands import providers_add

        gateway = gateway or mock.Mock(available=mock.Mock(return_value=True))
        err, out = io.StringIO(), io.StringIO()
        with (
            mock.patch.object(providers_add, "Gateway", return_value=gateway),
            mock.patch.object(
                providers_add.definitions, "load_profiles", return_value=load or {}
            ),
            mock.patch.object(providers_add.flows, "add", flow or mock.Mock()),
            redirect_stderr(err),
            redirect_stdout(out),
        ):
            code = providers_add.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_success_and_failure_status(self) -> None:
        ok = mock.Mock(return_value=flows.Result(["a"]))
        code, out, _ = self.run_main("-y", "p", flow=ok)
        self.assertEqual((code, out.strip()), (0, "added: 1; skipped: 0; failed: 0"))
        bad = mock.Mock(return_value=flows.Result(failed=[("p", "x")]))
        self.assertEqual(self.run_main("-y", "p", flow=bad)[0], 1)

    def test_error_paths_exit_1_with_a_message(self) -> None:
        missing = mock.Mock(available=mock.Mock(return_value=False))
        code, _, err = self.run_main("-y", "p", gateway=missing)
        self.assertEqual(code, 1)
        self.assertIn("not found", err)
        for error, text in (
            (EOFError(), "Interrupted"),
            (KeyboardInterrupt(), "Interrupted"),
            (getpass.GetPassWarning("echo"), "terminal echo"),
            (OpenShellMissing("x"), "not found"),
            (GatewayError("boom"), "boom"),
            (definitions.DefinitionError("bad dir"), "bad dir"),
        ):
            with self.subTest(error=error):
                code, _, err = self.run_main(
                    "-y", "p", flow=mock.Mock(side_effect=error)
                )
                self.assertEqual(code, 1)
                self.assertIn(text, err)


if __name__ == "__main__":
    unittest.main()
