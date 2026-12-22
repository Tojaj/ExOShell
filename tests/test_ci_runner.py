import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

from support import ROOT, load_module

RUNNER = ROOT / "scripts/run-unit-tests.py"
runner = load_module("run_unit_tests", RUNNER)
FAILED = "Test failed: test_example.Example.test_example"


class CiRunnerTests(unittest.TestCase):
    def run_fixture(self, source, *, module="test_example", allow=False, extra=()):
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, f"{module}.py").write_text(
                textwrap.dedent(source), encoding="utf-8"
            )
            command = [sys.executable, str(RUNNER), directory]
            if allow:
                command.append("--allow-missing-clients")
            if extra:
                command += ["--", *extra]
            # Do not let the parent suite's discovery directory leak into fixtures.
            environment = os.environ.copy()
            environment.pop("PYTHONPATH", None)
            return subprocess.run(
                command, check=False, capture_output=True, text=True, env=environment
            )

    def test_successful_suite(self):
        result = self.run_fixture("""
            import unittest
            class Example(unittest.TestCase):
                def test_ok(self):
                    self.assertEqual(2 + 2, 4)
        """)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_failures_errors_and_unexpected_skips_fail(self):
        for body, diagnostic in (
            ("self.fail('fixture failure')", FAILED),
            ("raise RuntimeError('fixture error')", FAILED),
            (
                (
                    "for i in range(2):\n            with self.subTest(i=i):\n"
                    "                self.assertEqual(i, 0)"
                ),
                FAILED,
            ),
            (
                "self.skipTest('missing fixture')",
                ("Unexpected skip: test_example.Example.test_example: missing fixture"),
            ),
        ):
            with self.subTest(body=body):
                result = self.run_fixture(
                    "import unittest\nclass Example(unittest.TestCase):\n"
                    f"    def test_example(self):\n        {body}\n",
                    allow=True,
                )
                self.assertNotEqual(result.returncode, 0, result.stderr)
                self.assertIn(diagnostic, result.stderr)

    def test_expected_failures_pass_and_unexpected_successes_fail(self):
        for body, passes in (
            (
                "@unittest.expectedFailure\ndef test_example(self):\n    self.fail()",
                True,
            ),
            ("@unittest.expectedFailure\ndef test_example(self):\n    pass", False),
            (
                "@pytest.mark.xfail(strict=True)\ndef test_example(self):\n    self.fail()",
                True,
            ),
            (
                "@pytest.mark.xfail(strict=True)\ndef test_example(self):\n    pass",
                False,
            ),
        ):
            with self.subTest(body=body):
                result = self.run_fixture(
                    "import unittest\nimport pytest\n"
                    "class Example(unittest.TestCase):\n"
                    + textwrap.indent(body, "    ")
                    + "\n"
                )
                self.assertEqual(result.returncode == 0, passes, result.stderr)
                self.assertNotIn("Unexpected skip", result.stderr)

    def test_import_errors_fail(self):
        result = self.run_fixture("import missing_module_for_runner_test\n")
        self.assertNotEqual(result.returncode, 0, result.stderr)

    def test_empty_suite_fails(self):
        result = self.run_fixture("", allow=True)
        self.assertNotEqual(result.returncode, 0, result.stderr)
        self.assertIn("No tests discovered", result.stderr)

    def test_extra_arguments_reach_pytest(self):
        source = (
            "import unittest\nclass Example(unittest.TestCase):\n"
            "    def test_kept(self):\n        pass\n"
            "    def test_dropped(self):\n        self.fail('selected')\n"
        )
        self.assertNotEqual(self.run_fixture(source).returncode, 0)
        result = self.run_fixture(source, extra=("-k", "kept"))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_allowed_skip_passes_only_with_the_option(self):
        method = "test_installed_codex_caches_and_refreshes_provider_placeholder"
        source = (
            "import unittest\nclass CodexAuthStartupTests(unittest.TestCase):\n"
            f"    def {method}(self):\n        self.skipTest('Codex is not installed')\n"
        )
        module = "test_codex_auth_startup"
        allowed = self.run_fixture(source, module=module, allow=True)
        self.assertEqual(allowed.returncode, 0, allowed.stderr)
        self.assertNotEqual(self.run_fixture(source, module=module).returncode, 0)

    def test_missing_client_allowlist_requires_matching_id_and_reason(self):
        check = runner.unexpected_skips
        self.assertTrue(runner.MISSING_CLIENT_SKIPS)
        for test_id, reasons in runner.MISSING_CLIENT_SKIPS.items():
            for reason in reasons:
                with self.subTest(test_id=test_id, reason=reason):
                    skip = (test_id, reason)
                    self.assertEqual(check([skip], True), [])
                    self.assertEqual(check([skip], False), [skip])
                    for other in (
                        (test_id, "writable /workspace is required"),
                        ("test_example.Example.test_example", reason),
                    ):
                        self.assertEqual(check([other], True), [other])

    def test_parallel_workers_are_counted(self):
        result = self.run_fixture(
            "def test_one():\n    pass\ndef test_two():\n    pass\n",
            extra=("-n", "2"),
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
