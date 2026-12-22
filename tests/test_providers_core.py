from __future__ import annotations

import json
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from exoshell.providers import definitions, steps
from exoshell.providers.gateway import (
    Gateway,
    GatewayError,
    Instance,
    OpenShellMissing,
)
from exoshell.providers.ui import (
    AssumeYesPrompter,
    NeedsInput,
    TerminalPrompter,
    prompter_for,
)


def completed(returncode: int = 0, stdout: str = "", stderr: str = "") -> mock.Mock:
    return mock.Mock(returncode=returncode, stdout=stdout, stderr=stderr)


def page(providers: list, token: str) -> mock.Mock:
    return completed(
        stdout=json.dumps({"providers": providers, "next_page_token": token})
    )


class GatewayProfileTests(unittest.TestCase):
    def test_imported_profiles_come_from_the_json_array(self) -> None:
        listed = completed(stdout='[{"id": "a"}, {"id": "b", "display_name": "B"}]')
        with mock.patch.object(subprocess, "run", return_value=listed):
            self.assertEqual(Gateway().imported_profile_ids(), {"a", "b"})

    def test_unexpected_profile_lists_are_errors(self) -> None:
        for response, message in (
            (completed(returncode=3), "exit 3"),
            (completed(stdout="ID  NAME"), "invalid JSON"),
            (completed(stdout='{"profiles": []}'), "unexpected response"),
            (completed(stdout='["a"]'), "unexpected response"),
        ):
            with (
                self.subTest(message=message),
                mock.patch.object(subprocess, "run", return_value=response),
                self.assertRaisesRegex(GatewayError, message),
            ):
                Gateway().imported_profile_ids()

    def test_missing_openshell_is_reported(self) -> None:
        error = FileNotFoundError(2, "missing", "openshell")
        with mock.patch.object(subprocess, "run", side_effect=error):
            self.assertFalse(Gateway().available())
            with self.assertRaises(OpenShellMissing):
                Gateway().instances()
        with (
            mock.patch.object(subprocess, "run", side_effect=FileNotFoundError("x")),
            self.assertRaises(FileNotFoundError),
        ):
            Gateway().instances()

    def test_export_lint_import_and_update(self) -> None:
        gateway = Gateway()
        with mock.patch.object(
            subprocess, "run", return_value=completed(stdout="a: 1\n")
        ):
            self.assertEqual(gateway.export_profile("p"), {"a": 1})
        with (
            mock.patch.object(
                subprocess, "run", return_value=completed(stdout="- x\n")
            ),
            self.assertRaises(GatewayError),
        ):
            gateway.export_profile("p")
        with (
            mock.patch.object(
                subprocess, "run", return_value=completed(1, stderr="gone")
            ),
            self.assertRaises(GatewayError) as caught,
        ):
            gateway.export_profile("p")
        self.assertEqual(caught.exception.output, "gone")
        path = Path("p.yaml")
        with mock.patch.object(subprocess, "run", return_value=completed()):
            self.assertTrue(gateway.lint(path).ok)
            self.assertTrue(gateway.import_profile(path).imported)
            self.assertEqual(gateway.update_profile("p", path), "")
        exists = completed(1, stdout="profile already exists\n")
        with mock.patch.object(subprocess, "run", return_value=exists):
            self.assertTrue(gateway.lint(path).already_imported)
            self.assertTrue(gateway.import_profile(path).already_imported)
        broken = completed(1, stdout="bad profile\n")
        with mock.patch.object(subprocess, "run", return_value=broken):
            self.assertFalse(gateway.lint(path).ok)
            self.assertFalse(gateway.import_profile(path).already_imported)
            with self.assertRaises(GatewayError):
                gateway.update_profile("p", path)


class GatewayInstanceTests(unittest.TestCase):
    def test_instances_follow_pages_and_default_missing_keys(self) -> None:
        first = [{"name": "one", "type": "t", "credential_keys": ["K"]}]
        second = [{"name": "two", "type": "t"}]
        with mock.patch.object(
            subprocess, "run", side_effect=[page(first, "n"), page(second, "")]
        ) as execute:
            self.assertEqual(
                Gateway().instances(),
                [Instance("one", "t", ["K"]), Instance("two", "t", [])],
            )
        self.assertEqual(execute.call_args.args[0][-2:], ["--page-token", "n"])

    def test_instances_reject_bad_responses(self) -> None:
        good = [{"name": "one", "type": "t"}]
        for responses in (
            [page(good, "n"), page(good, "n")],  # repeated token
            [page([{"name": 1}], "")],
            [page(["text"], "")],
            [page([{"name": "a", "type": "t", "credential_keys": "K"}], "")],
            [page([{"name": "a", "type": "t", "credential_keys": [1]}], "")],
            [completed(stdout="[]")],
            [completed(stdout="not json")],
            [completed(returncode=2)],
        ):
            with (
                self.subTest(responses=responses),
                mock.patch.object(subprocess, "run", side_effect=responses),
                self.assertRaises(GatewayError),
            ):
                Gateway().instances()


class GatewaySandboxTests(unittest.TestCase):
    def test_sandboxes_follow_pages(self) -> None:
        pages = [
            completed(stdout=json.dumps({"sandboxes": s, "next_page_token": t}))
            for s, t in (([{"name": "one"}], "n"), ([{"name": "two"}], ""))
        ]
        with mock.patch.object(subprocess, "run", side_effect=pages) as execute:
            self.assertEqual(Gateway().sandboxes("a=b"), ["one", "two"])
        command = execute.call_args.args[0]
        self.assertEqual(command[3:5], ["--selector", "a=b"])
        self.assertEqual(command[-2:], ["--page-token", "n"])


class GatewaySecretTests(unittest.TestCase):
    def test_secrets_travel_in_the_environment_only(self) -> None:
        with mock.patch.object(subprocess, "run", return_value=completed()) as execute:
            Gateway().create("n", "t", {"B": "two", "A": "one"})
            Gateway().set_credentials("n", {"A": "one"})
        create, update = execute.call_args_list
        self.assertEqual(
            create.args[0],
            ["openshell", "provider", "create", "--name", "n", "--type", "t"]
            + ["--credential", "A", "--credential", "B"],
        )
        self.assertEqual(
            update.args[0],
            ["openshell", "provider", "update", "n", "--credential", "A"],
        )
        for call in (create, update):
            self.assertNotIn("one", call.args[0])
            self.assertEqual(call.kwargs["env"]["A"], "one")
            self.assertEqual(call.kwargs["stdin"], subprocess.DEVNULL)

    def test_failure_mentions_the_exit_status_not_the_output(self) -> None:
        with (
            mock.patch.object(subprocess, "run", return_value=completed(4)),
            self.assertRaisesRegex(GatewayError, "failed for n .exit 4"),
        ):
            Gateway().create("n", "t", {})


class DefinitionTests(unittest.TestCase):
    def test_rotation_slots_are_the_stored_and_the_missing_required_ones(self) -> None:
        profile = {
            "credentials": [
                {"name": "token", "env_vars": ["A", "B"], "description": "Token"},
                {"name": "other", "required": False},
            ]
        }
        for stored, expected in (
            (["B", "C"], [("Token", ["B"])]),
            (["other"], [("Token", ["A", "B"]), ("other", ["other"])]),
            ([], [("Token", ["A", "B"])]),
        ):
            with self.subTest(stored=stored):
                self.assertEqual(definitions.rotation_slots(stored, profile), expected)

    def test_load_profiles_without_a_warning_callback(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as temporary:
            (Path(temporary) / "a.yaml").write_text("id: [\n")
            self.assertEqual(definitions.load_profiles(Path(temporary)), {})


class PrompterTests(unittest.TestCase):
    def test_prompter_for_selects_the_implementation(self) -> None:
        self.assertIsInstance(prompter_for(True), AssumeYesPrompter)
        self.assertIsInstance(prompter_for(False), TerminalPrompter)

    def test_assume_yes_confirms_and_refuses_everything_else(self) -> None:
        ui = AssumeYesPrompter()
        self.assertTrue(ui.confirm("go"))
        for call in (
            lambda: ui.choose("t", ["a"]),
            lambda: ui.text("p"),
            lambda: ui.secret("s"),
        ):
            with self.assertRaises(NeedsInput):
                call()

    def test_terminal_prompter_answers(self) -> None:
        ui = TerminalPrompter()
        with mock.patch("builtins.input", side_effect=["Y", "n", EOFError]):
            self.assertTrue(ui.confirm("go"))
            self.assertFalse(ui.confirm("go"))
            self.assertEqual(ui.text("p"), "")
        with mock.patch("builtins.input", side_effect=["x", "9", "2"]):
            self.assertEqual(ui.choose("t", ["a", "b"]), 1)
        with mock.patch("builtins.input", return_value=""):
            self.assertIsNone(ui.choose("t", ["a"]))
        with mock.patch("getpass.getpass", return_value="s3") as ask:
            self.assertEqual(ui.secret("Key"), "s3")
        self.assertEqual(ask.call_args.args[0], "Key (Enter to skip): ")
        ui.info("i")
        ui.warn("w")


class StepTests(unittest.TestCase):
    def setUp(self) -> None:
        self.gateway = mock.Mock(spec=Gateway)
        self.ui = mock.Mock(spec=TerminalPrompter)
        self.path = Path("p.yaml")

    def test_lint_outcomes(self) -> None:
        from exoshell.providers.gateway import LintResult

        for result, expected in (
            (LintResult(True), True),
            (LintResult(True, "profile already exists", True), True),
            (LintResult(False, "bad", False), False),
        ):
            self.gateway.lint.return_value = result
            self.assertEqual(
                steps.lint_profile(self.gateway, self.ui, self.path), expected
            )

    def test_import_outcomes(self) -> None:
        from exoshell.providers.gateway import ImportResult

        for result, expected in (
            (ImportResult(True, output="done"), True),
            (ImportResult(False, True, "exists"), False),
            (ImportResult(False, False, "bad"), False),
        ):
            self.gateway.import_profile.return_value = result
            self.assertEqual(
                steps.import_profile(self.gateway, self.ui, "p", self.path), expected
            )


if __name__ == "__main__":
    unittest.main()
