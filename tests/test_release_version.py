from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from support import ROOT, load_module

check = load_module("check_release_version", ROOT / "scripts/check-release-version.py")


class ReleaseVersionTests(unittest.TestCase):
    def test_matching_final_version_passes(self) -> None:
        self.assertIsNone(check.check("v1.2.3", "1.2.3"))

    def test_mismatched_tag_fails(self) -> None:
        self.assertIn("does not match", check.check("v1.2.4", "1.2.3"))
        self.assertIn("does not match", check.check("1.2.3", "1.2.3"))

    def test_non_final_versions_are_not_releasable(self) -> None:
        for version in ("0.0.0.dev0", "1.2.3rc1", "1.2.3+local", "1.2"):
            self.assertIn("not a final", check.check(f"v{version}", version), version)

    def test_reads_the_version_from_a_file(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            init = Path(temporary) / "__init__.py"
            init.write_text('"""Doc."""\n\n__version__ = "3.4.5"\n')
            self.assertEqual(check.package_version(init), "3.4.5")
            init.write_text("nothing here\n")
            with self.assertRaises(ValueError):
                check.package_version(init)

    def test_repository_version_is_a_known_development_placeholder_or_final(
        self,
    ) -> None:
        version = check.package_version()
        self.assertRegex(version, r"^\d+\.\d+\.\d+(\.dev\d+)?$")

    def test_command_line_exit_codes(self) -> None:
        script = str(ROOT / "scripts/check-release-version.py")
        bad = subprocess.run(
            [sys.executable, script, "v9.9.9"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(bad.returncode, 1)
        self.assertIn("error:", bad.stderr)
        usage = subprocess.run(
            [sys.executable, script], capture_output=True, text=True, check=False
        )
        self.assertEqual(usage.returncode, 2)


if __name__ == "__main__":
    unittest.main()
