from __future__ import annotations

import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from support import ROOT, load_launcher

launcher = load_launcher()


class PolicyLookupTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.cwd = Path(self.temp.name).resolve()
        self.data = self.cwd / "data"
        (self.data / "policies").mkdir(parents=True)
        (self.data / "policies/policy.yaml").write_text("version: 1\n")
        patcher = mock.patch.dict(
            os.environ,
            {
                "EXOSHELL_DATA_DIRS": str(self.data),
                "XDG_CONFIG_HOME": str(self.cwd / "xdg"),
            },
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def settings(self, *arguments: str) -> dict:
        args = launcher.parser().parse_args(["--no-share", *arguments])
        return launcher.resolve_settings(args, {}, cwd=self.cwd)

    def test_missing_relative_policy_is_found_in_the_data_directories(self) -> None:
        policy = self.settings("--policy", "policies/policy.yaml")["policy"]
        self.assertEqual(policy, (self.data / "policies/policy.yaml").resolve())

    def test_a_file_in_the_working_directory_wins(self) -> None:
        (self.cwd / "policies").mkdir()
        local = self.cwd / "policies/policy.yaml"
        local.write_text("version: 2\n")
        self.assertEqual(
            self.settings("--policy", "policies/policy.yaml")["policy"], local.resolve()
        )

    def test_bundled_policy_resolves_without_any_override(self) -> None:
        with mock.patch.dict(os.environ, {"EXOSHELL_DATA_DIRS": ""}):
            policy = self.settings("--policy", "policies/policy.yaml")["policy"]
        self.assertEqual(policy, (ROOT / "policies/policy.yaml").resolve())

    def test_builtin_policy_ignores_the_working_directory(self) -> None:
        (self.cwd / "policies").mkdir()
        (self.cwd / "policies/policy.yaml").write_text("version: 2\n")
        config = self.cwd / "exoshell.local.toml"
        config.write_text('policy = "builtin:policy"\n')
        wanted = (self.data / "policies/policy.yaml").resolve()
        self.assertEqual(self.settings("--policy", "builtin:policy")["policy"], wanted)
        self.assertEqual(launcher.load_config(config)[1]["policy"], wanted)

    def test_unknown_builtin_policy_lists_the_available_ones(self) -> None:
        for name in ("nothing", "", "../policies/policy", "policy.yaml"):
            with (
                self.subTest(name=name),
                self.assertRaisesRegex(
                    launcher.LauncherError, "available: .*builtin:policy"
                ),
            ):
                self.settings("--policy", f"builtin:{name}")

    def test_warns_only_when_the_agent_could_change_the_policy(self) -> None:
        share = self.cwd / "project"
        share.mkdir()
        shared = share / "policy.yaml"
        shared.write_text("version: 1\n")
        outside = self.data / "policies/policy.yaml"
        link = share / "link.yaml"
        link.symlink_to(outside)
        for policy, warned in ((shared, True), (link, True), (outside, False)):
            args = launcher.parser().parse_args(["--policy", str(policy), str(share)])
            with (
                self.subTest(policy=policy),
                mock.patch("sys.stderr", new=io.StringIO()) as stderr,
            ):
                launcher.resolve_settings(args, {}, cwd=self.cwd)
                self.assertEqual("shared directory" in stderr.getvalue(), warned)

    def test_absolute_and_home_paths_are_never_searched(self) -> None:
        missing = self.cwd / "nowhere/policy.yaml"
        with self.assertRaisesRegex(launcher.LauncherError, "does not exist"):
            self.settings("--policy", str(missing))
        with self.assertRaisesRegex(launcher.LauncherError, "does not exist"):
            self.settings("--policy", "~/policies/policy.yaml")

    def test_parent_directory_paths_are_never_searched(self) -> None:
        with self.assertRaisesRegex(launcher.LauncherError, "does not exist"):
            self.settings("--policy", "../policies/policy.yaml")

    def test_unknown_relative_policy_is_still_an_error(self) -> None:
        with self.assertRaisesRegex(launcher.LauncherError, "does not exist"):
            self.settings("--policy", "policies/nothing.yaml")

    def test_configured_policy_uses_the_same_lookup(self) -> None:
        config = self.cwd / "config" / "exoshell.local.toml"
        config.parent.mkdir()
        config.write_text('policy = "policies/policy.yaml"\n')
        data = launcher.load_config(config)[1]
        self.assertEqual(data["policy"], self.data / "policies/policy.yaml")


if __name__ == "__main__":
    unittest.main()
