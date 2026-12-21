from __future__ import annotations

import io
import sys
import types
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from exoshell import __version__, cli
from exoshell.commands import COMMANDS, Command


def run(*argv: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        status = cli.main(list(argv))
    return status, out.getvalue(), err.getvalue()


class CliTests(unittest.TestCase):
    def test_no_arguments_prints_usage_and_fails(self) -> None:
        status, out, _ = run()
        self.assertEqual(status, 2)
        for command in COMMANDS:
            self.assertIn(command.name, out)

    def test_help_and_version_succeed(self) -> None:
        self.assertEqual(run("--help")[0], 0)
        status, out, _ = run("--version")
        self.assertEqual((status, out.strip()), (0, f"exoshell {__version__}"))

    def test_unknown_command_is_an_error(self) -> None:
        status, out, err = run("nope")
        self.assertEqual((status, out), (2, ""))
        self.assertIn("unknown command 'nope'", err)

    def test_group_without_subcommand_lists_the_group(self) -> None:
        status, out, _ = run("image")
        self.assertEqual(status, 2)
        self.assertIn("image build", out)
        self.assertNotIn("agent", out)
        self.assertEqual(run("image", "--help")[0], 0)

    def test_providers_is_a_command_and_a_group(self) -> None:
        names = [command.name for command in COMMANDS]
        self.assertIn("providers", names)
        self.assertIn("providers status", names)
        self.assertEqual(cli.find_command(["providers"])[0].name, "providers")
        self.assertEqual(
            cli.find_command(["providers", "setup", "-y"])[0].name, "providers setup"
        )

    def test_dispatch_passes_remaining_arguments_and_status(self) -> None:
        seen: list[list[str]] = []
        fake = types.SimpleNamespace(main=lambda argv: seen.append(list(argv)) or 7)
        table = (Command("providers setup", "x", "fake.setup"),)
        with (
            mock.patch.object(cli, "COMMANDS", table),
            mock.patch.dict(sys.modules, {"fake.setup": fake}),
        ):
            status, _, _ = run("providers", "setup", "--yes", "id")
        self.assertEqual((status, seen), (7, [["--yes", "id"]]))

    def test_every_registered_module_has_main_and_unique_names(self) -> None:
        names = [command.name for command in COMMANDS]
        self.assertEqual(len(names), len(set(names)))
        for command in COMMANDS:
            module = __import__(command.module, fromlist=["main"])
            self.assertTrue(callable(module.main), command.module)


if __name__ == "__main__":
    unittest.main()
