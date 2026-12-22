from __future__ import annotations

import io
import json
import os
import stat
import sys
import tempfile
import textwrap
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from exoshell import cli, completion, images, state
from exoshell.commands import uninstall


class CompletionTests(unittest.TestCase):
    def test_top_level_commands_and_flags(self) -> None:
        self.assertIn("providers", completion.candidates([""]))
        self.assertEqual(completion.candidates(["prov"]), ["providers"])
        self.assertEqual(completion.candidates(["--v"]), ["--version"])

    def test_group_subcommands(self) -> None:
        got = completion.candidates(["providers", ""])
        self.assertEqual(got[:4], ["add", "remove", "rotate", "status"])
        self.assertIn("exoshell-github-cli", got)  # profile IDs follow
        self.assertEqual(completion.candidates(["providers", "sy"]), ["sync"])

    def test_options_come_from_the_command_parser(self) -> None:
        options = completion.candidates(["providers", "sync", "--"])
        self.assertIn("--check", options)
        self.assertIn("--yes", options)
        self.assertEqual(
            completion.candidates(["providers", "sync", "--c"]), ["--check"]
        )

    def test_option_choices_are_suggested(self) -> None:
        self.assertEqual(
            completion.candidates(["agent", "--agent", ""]),
            ["codex", "claude", "opencode"],
        )

    def test_profile_ids_complete_positionals(self) -> None:
        ids = completion.candidates(["providers", "sync", "exoshell-gith"])
        self.assertEqual(ids, ["exoshell-github-cli"])

    def test_free_form_values_give_no_candidates(self) -> None:
        self.assertEqual(completion.candidates(["image", "pull", "--image", ""]), [])
        self.assertEqual(completion.candidates(["nope", ""]), [])

    def test_complete_command_prints_one_candidate_per_line(self) -> None:
        out = io.StringIO()
        with redirect_stdout(out):
            status = cli.main(["__complete", "--", "providers", ""])
        self.assertEqual(status, 0)
        self.assertEqual(
            out.getvalue().splitlines()[:4], ["add", "remove", "rotate", "status"]
        )

    def test_completion_script_registers_the_function(self) -> None:
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(cli.main(["completion", "bash"]), 0)
        self.assertIn("complete -F _exoshell exoshell", out.getvalue())
        out = io.StringIO()
        with redirect_stdout(out):
            cli.main(["completion", "zsh"])
        self.assertIn("bashcompinit", out.getvalue())

    def test_every_registered_command_can_build_a_parser(self) -> None:
        for command in cli.COMMANDS:
            self.assertIsNotNone(completion._parser(command), command.name)


# The fakes need only the standard library; -S skips site setup, which is slow
# under coverage because these tests start many of them.
FAKE_OPENSHELL = textwrap.dedent(f"""\
    #!{sys.executable} -S
    import json, os, sys
    path = os.environ["FAKE_STATE"]
    state = json.load(open(path))
    a = sys.argv[1:]
    state["calls"].append(a)
    code = 0
    if a[:2] == ["sandbox", "list"]:
        names = [{{"name": n}} for n in state["sandboxes"]]
        print(json.dumps({{"sandboxes": names, "next_page_token": ""}}))
    elif a[:2] == ["sandbox", "delete"]:
        state["sandboxes"].remove(a[2])
    elif a[:3] == ["provider", "list", "-o"]:
        print(json.dumps({{"providers": state["providers"], "next_page_token": ""}}))
    elif a[:2] == ["provider", "delete"]:
        state["providers"] = [p for p in state["providers"] if p["name"] != a[2]]
    elif a[:4] == ["provider", "profile", "list", "-o"]:
        print(json.dumps([{{"id": i}} for i in state["profiles"]]))
    elif a[:3] == ["provider", "profile", "delete"]:
        state["profiles"].remove(a[3])
    elif a == ["--help"]:
        pass
    else:
        code = 99
    json.dump(state, open(path, "w"))
    sys.exit(code)
""")

FAKE_PODMAN = textwrap.dedent(f"""\
    #!{sys.executable} -S
    import json, os, sys
    path = os.environ["FAKE_STATE"]
    state = json.load(open(path))
    a = sys.argv[1:]
    state["calls"].append(["podman"] + a)
    if a[0] == "images":
        print("\\n".join(state["images"]))
    elif a[0] == "rmi":
        state["images"].remove(a[1])
    json.dump(state, open(path, "w"))
""")


class UninstallTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        for name, body in (("openshell", FAKE_OPENSHELL), ("podman", FAKE_PODMAN)):
            (bin_dir / name).write_text(body)
            (bin_dir / name).chmod(0o755 | stat.S_IXUSR)
        self.state_path = self.root / "fake.json"
        self.state_path.write_text(
            json.dumps(
                {
                    "calls": [],
                    "sandboxes": ["sb-1", "sb-2"],
                    "providers": [
                        {"name": "my-github", "type": "exoshell-github-cli"},
                        {"name": "other", "type": "someone-elses-profile"},
                    ],
                    "profiles": ["exoshell-github-cli", "custom-profile"],
                    "images": [
                        images.CHECKOUT_BASE_IMAGE,
                        f"{images.REGISTRY_IMAGE}:main",
                        "docker.io/library/alpine:latest",
                    ],
                }
            )
        )
        home = self.root / "state"
        patcher = mock.patch.dict(
            os.environ,
            {
                "PATH": f"{bin_dir}:{os.environ['PATH']}",
                "FAKE_STATE": str(self.state_path),
                "XDG_STATE_HOME": str(home),
                "XDG_CONFIG_HOME": str(self.root / "config"),
            },
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        state.record(state.IMAGE_KEY, "1.0.0")

    @property
    def fake(self) -> dict:
        return json.loads(self.state_path.read_text())

    def run_main(self, *arguments: str, answers: tuple[str, ...] = ()):
        out, err = io.StringIO(), io.StringIO()
        with (
            redirect_stdout(out),
            redirect_stderr(err),
            mock.patch("builtins.input", side_effect=list(answers)),
        ):
            status = uninstall.main(list(arguments))
        return status, out.getvalue(), err.getvalue()

    def test_dry_run_lists_only_exoshell_things_and_removes_nothing(self) -> None:
        before = self.fake
        status, out, _ = self.run_main("--dry-run")
        self.assertEqual(status, 0)
        for expected in ("sb-1", "my-github", "exoshell-github-cli", "stamp.toml"):
            self.assertIn(expected, out)
        for other in ("other", "custom-profile", "alpine"):
            self.assertNotIn(other, out)
        self.assertEqual(self.fake["sandboxes"], before["sandboxes"])
        self.assertTrue(state.stamp_path().exists())

    def test_yes_keeps_providers_and_profiles_but_removes_the_rest(self) -> None:
        status, out, _ = self.run_main("--yes")
        self.assertEqual(status, 0)
        fake = self.fake
        self.assertEqual(fake["sandboxes"], [])
        self.assertEqual(len(fake["providers"]), 2)
        self.assertIn("exoshell-github-cli", fake["profiles"])
        self.assertEqual(fake["images"], ["docker.io/library/alpine:latest"])
        self.assertFalse(state.stamp_path().exists())
        self.assertIn("kept (holds credentials", out)

    def test_include_providers_removes_instances_before_profiles(self) -> None:
        self.run_main("--yes", "--include-providers")
        fake = self.fake
        self.assertEqual([p["name"] for p in fake["providers"]], ["other"])
        self.assertEqual(fake["profiles"], ["custom-profile"])
        deletes = [c for c in fake["calls"] if "delete" in c]
        self.assertLess(
            deletes.index(["provider", "delete", "my-github"]),
            deletes.index(["provider", "profile", "delete", "exoshell-github-cli"]),
        )

    def test_declining_a_group_keeps_it(self) -> None:
        self.run_main(answers=("n", "n", "n", "n", "n"))
        fake = self.fake
        self.assertEqual(fake["sandboxes"], ["sb-1", "sb-2"])
        self.assertEqual(len(fake["images"]), 3)
        self.assertTrue(state.stamp_path().exists())

    def test_failed_removal_sets_the_exit_status(self) -> None:
        with mock.patch.object(uninstall, "_delete", return_value=False):
            status, _, _ = self.run_main("--yes")
        self.assertEqual(status, 1)

    def test_oauth_state_is_listed_and_removed_with_its_directories(self) -> None:
        oauth_file = state.state_dir() / "oauth" / "atlassian-mcp.json"
        oauth_file.parent.mkdir(parents=True)
        oauth_file.write_text("{}")
        _, out, _ = self.run_main("--dry-run")
        self.assertIn("atlassian-mcp.json", out)
        self.run_main("--yes")
        self.assertTrue(oauth_file.exists())  # holds a refresh token: kept with --yes
        self.run_main("--yes", "--include-providers")
        self.assertFalse(oauth_file.exists())
        self.assertFalse(state.state_dir().exists())  # emptied, so removed too

    def test_user_configuration_is_never_touched(self) -> None:
        config = self.root / "config" / "exoshell"
        config.mkdir(parents=True)
        (config / "exoshell.local.toml").write_text("x = 1\n")
        self.run_main("--yes", "--include-providers")
        self.assertTrue((config / "exoshell.local.toml").exists())


if __name__ == "__main__":
    unittest.main()
