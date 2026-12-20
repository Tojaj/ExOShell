import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

RUNNER = Path(__file__).resolve().parents[1] / "scripts/run-unit-tests.py"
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

    def test_missing_client_allowlist_requires_matching_id_and_reason(self):
        for module, class_name, method, reason in (
            (
                "test_atlassian_mcp_startup",
                "InstalledClientTests",
                "test_codex_accepts_managed_override_after_conflicting_cli_value",
                "Codex is not installed",
            ),
            (
                "test_atlassian_mcp_startup",
                "InstalledClientTests",
                "test_opencode_runtime_override_wins_over_image_and_inline_settings",
                "OpenCode is not installed",
            ),
            (
                "test_atlassian_mcp_startup",
                "InstalledClientTests",
                "test_opencode_runtime_override_wins_over_image_and_inline_settings",
                "OpenCode v2 is not installed",
            ),
            (
                "test_atlassian_mcp_startup",
                "InstalledClientTests",
                "test_claude_connects_when_enabled_and_blocks_project_entry_when_disabled",
                "Claude Code is not installed",
            ),
            (
                "test_codex_auth_startup",
                "CodexAuthStartupTests",
                "test_installed_codex_caches_and_refreshes_provider_placeholder",
                "Codex is not installed",
            ),
            (
                "test_skills",
                "SkillTests",
                "test_installed_claude_discovers_skill_through_directory_symlink",
                "Claude Code is not installed",
            ),
        ):
            with self.subTest(module=module, method=method, reason=reason):
                source = (
                    f"import unittest\nclass {class_name}(unittest.TestCase):\n"
                    f"    def {method}(self):\n        self.skipTest({reason!r})\n"
                )
                result = self.run_fixture(source, module=module, allow=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                strict = self.run_fixture(source, module=module)
                self.assertNotEqual(strict.returncode, 0, strict.stderr)
                wrong_reason = self.run_fixture(
                    source.replace(reason, "writable /workspace is required"),
                    module=module,
                    allow=True,
                )
                self.assertNotEqual(wrong_reason.returncode, 0, wrong_reason.stderr)
                wrong_id = self.run_fixture(source, allow=True)
                self.assertNotEqual(wrong_id.returncode, 0, wrong_id.stderr)
