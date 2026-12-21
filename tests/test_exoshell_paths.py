from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from exoshell import paths


def write(directory: Path, kind: str, name: str, text: str = "x") -> Path:
    target = directory / kind
    target.mkdir(parents=True, exist_ok=True)
    path = target / name
    path.write_text(text, encoding="utf-8")
    return path


class DataDirTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.user = self.root / "config"
        self.system = self.root / "etc"
        self.share = self.root / "share"
        self.bundled = self.root / "bundled"
        self.bundled.mkdir()
        patcher = mock.patch.dict(
            os.environ,
            {"XDG_CONFIG_HOME": str(self.user), "EXOSHELL_DATA_DIRS": ""},
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def dirs(self) -> list[Path]:
        return paths.data_dirs(
            bundled=self.bundled, system_dirs=(self.system, self.share)
        )

    def test_installed_order_ends_with_bundled(self) -> None:
        self.assertEqual(
            self.dirs(),
            [self.user / "exoshell", self.system, self.share, self.bundled],
        )

    def test_checkout_wins_over_system_dirs(self) -> None:
        (self.bundled / ".git").mkdir()
        self.assertEqual(
            self.dirs(),
            [self.user / "exoshell", self.bundled, self.system, self.share],
        )

    def test_env_dirs_come_first_and_relative_entries_are_ignored(self) -> None:
        extra = self.root / "extra"
        value = os.pathsep.join(["relative/dir", str(extra), ""])
        with mock.patch.dict(os.environ, {"EXOSHELL_DATA_DIRS": value}):
            self.assertEqual(self.dirs()[0], extra)
            self.assertNotIn(Path("relative/dir"), self.dirs())

    def test_relative_xdg_config_home_uses_home_config(self) -> None:
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": "relative"}):
            self.assertEqual(
                paths.user_config_dir(), Path.home() / ".config" / "exoshell"
            )

    def test_user_file_shadows_system_file_by_name(self) -> None:
        write(self.bundled, "provider-profiles", "a.yaml", "bundled")
        write(self.system, "provider-profiles", "a.yaml", "system")
        user_file = write(self.user / "exoshell", "provider-profiles", "a.yaml", "user")
        found = paths.list_resources(
            "provider-profiles", bundled=self.bundled, system_dirs=(self.system,)
        )
        self.assertEqual(found, {"a.yaml": user_file})

    def test_resources_are_a_union_across_layers(self) -> None:
        one = write(self.bundled, "policy-overlays", "one.yaml")
        two = write(self.system, "policy-overlays", "two.yaml")
        found = paths.list_resources(
            "policy-overlays", bundled=self.bundled, system_dirs=(self.system,)
        )
        self.assertEqual(found, {"one.yaml": one, "two.yaml": two})

    def test_find_resource_returns_none_when_missing(self) -> None:
        self.assertIsNone(
            paths.find_resource(
                "policy-overlays",
                "none.yaml",
                bundled=self.bundled,
                system_dirs=(self.system,),
            )
        )

    def test_working_directory_is_not_searched(self) -> None:
        write(self.root, "provider-profiles", "cwd.yaml")
        previous = Path.cwd()
        os.chdir(self.root)
        self.addCleanup(os.chdir, previous)
        found = paths.list_resources(
            "provider-profiles", bundled=self.bundled, system_dirs=(self.system,)
        )
        self.assertEqual(found, {})

    def test_find_dir_returns_highest_precedence_directory(self) -> None:
        write(self.bundled, "sandboxes/local-user", "Dockerfile")
        user_dir = write(self.user / "exoshell", "sandboxes/local-user", "Dockerfile")
        found = paths.find_dir(
            "sandboxes", "local-user", bundled=self.bundled, system_dirs=(self.system,)
        )
        self.assertEqual(found, user_dir.parent)
        self.assertIsNone(
            paths.find_dir(
                "sandboxes", "none", bundled=self.bundled, system_dirs=(self.system,)
            )
        )

    def test_find_relative_file_rejects_escapes(self) -> None:
        write(self.bundled, "policies", "policy.yaml")
        kwargs = {"bundled": self.bundled, "system_dirs": (self.system,)}
        self.assertEqual(
            paths.find_relative_file(Path("policies/policy.yaml"), **kwargs),
            self.bundled / "policies/policy.yaml",
        )
        for bad in (
            "../policies/policy.yaml",
            str(self.bundled / "policies/policy.yaml"),
        ):
            self.assertIsNone(paths.find_relative_file(Path(bad), **kwargs))

    def test_repository_data_resolves_from_checkout(self) -> None:
        found = paths.list_resources("provider-profiles")
        self.assertIn("provider-codex-cli.yaml", found)


if __name__ == "__main__":
    unittest.main()
