from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from exoshell import gateway_config, images

PODMAN = '[openshell]\nversion = 2\n[openshell.drivers.podman]\nuserns = "{}"\n'


class GatewayConfigTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.base = self.root / "openshell" / "gateway.toml"
        self.base.parent.mkdir()
        patcher = mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.root)})
        patcher.start()
        self.addCleanup(patcher.stop)
        for name in ("OPENSHELL_GATEWAY_CONFIG", "OPENSHELL_GATEWAY_CONFIG_DIR"):
            unset = mock.patch.dict(os.environ)
            unset.start()
            os.environ.pop(name, None)
            self.addCleanup(unset.stop)

    def drop_in(self, name: str, text: str) -> None:
        directory = self.base.parent / "gateway.d"
        directory.mkdir(exist_ok=True)
        (directory / name).write_text(text)

    def test_no_config_found(self) -> None:
        setting = gateway_config.read_userns()
        self.assertEqual(setting.sources, ())
        self.assertIsNone(gateway_config.userns_hint())

    def test_base_file_under_xdg_config_home(self) -> None:
        self.base.write_text(PODMAN.format("keep-id"))
        self.assertEqual(gateway_config.read_userns().value, "keep-id")
        hint = gateway_config.userns_hint()
        self.assertIn('gateway userns is "keep-id"', hint)
        self.assertIn(images.gateway_userns(), hint)

    def test_later_drop_in_wins_and_unrelated_ones_keep_the_value(self) -> None:
        self.base.write_text(PODMAN.format("keep-id"))
        self.drop_in("10-podman.toml", PODMAN.format("KEEP-ID:gid=1000,uid=1000"))
        self.drop_in("20-other.toml", "[openshell]\nversion = 2\n")
        setting = gateway_config.read_userns()
        self.assertEqual(len(setting.sources), 3)
        self.assertTrue(
            gateway_config.same_userns(setting.value, images.gateway_userns())
        )
        self.assertIsNone(gateway_config.userns_hint())

    def test_empty_config_dir_turns_drop_ins_off(self) -> None:
        self.base.write_text(PODMAN.format("keep-id"))
        self.drop_in("10-podman.toml", PODMAN.format(images.gateway_userns()))
        with mock.patch.dict(os.environ, {"OPENSHELL_GATEWAY_CONFIG_DIR": ""}):
            self.assertEqual(gateway_config.read_userns().value, "keep-id")

    def test_explicit_config_path(self) -> None:
        other = self.root / "custom.toml"
        other.write_text(PODMAN.format(images.gateway_userns()))
        with mock.patch.dict(os.environ, {"OPENSHELL_GATEWAY_CONFIG": str(other)}):
            self.assertEqual(gateway_config.read_userns().sources, (other,))
            self.assertIsNone(gateway_config.userns_hint())

    def test_unset_and_malformed(self) -> None:
        self.base.write_text("[openshell]\nversion = 2\n")
        self.assertIn("is unset", gateway_config.userns_hint())
        self.base.write_text("not toml [")
        self.assertIn("could not read", gateway_config.userns_hint())

    def test_same_userns_is_order_and_case_insensitive(self) -> None:
        self.assertTrue(
            gateway_config.same_userns(
                "keep-id:gid=1000,uid=1000", "keep-id:uid=1000,gid=1000"
            )
        )
        self.assertFalse(
            gateway_config.same_userns("keep-id", "keep-id:uid=1000,gid=1000")
        )
        self.assertFalse(gateway_config.same_userns(None, "keep-id"))


if __name__ == "__main__":
    unittest.main()
