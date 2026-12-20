import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

RUNNER = Path(__file__).resolve().parents[1] / "scripts/run-unit-tests.py"
try:
    import pytest  # noqa: F401
except ImportError:
    RUNNERS = ("unittest",)
else:
    RUNNERS = ("pytest", "unittest")


class CiRunnerTests(unittest.TestCase):
    def run_fixture(
        self, source, *, module="test_example", allow=False, runner="unittest"
    ):
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, f"{module}.py").write_text(
                textwrap.dedent(source), encoding="utf-8"
            )
            command = [sys.executable, str(RUNNER), directory, "--runner", runner]
            if allow:
                command.append("--allow-missing-clients")
            # Do not let the parent suite's discovery directory leak into fixtures.
            environment = os.environ.copy()
            environment.pop("PYTHONPATH", None)
            return subprocess.run(
                command, check=False, capture_output=True, text=True, env=environment
            )

    def test_successful_suite(self):
        for runner in RUNNERS:
            with self.subTest(runner=runner):
                result = self.run_fixture(
                    """
                    import unittest
                    class Example(unittest.TestCase):
                        def test_ok(self):
                            self.assertEqual(2 + 2, 4)
                    """,
                    runner=runner,
                )
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_failures_errors_and_unexpected_skips_fail(self):
        failed = "Test failed: test_example.Example.test_example"
        for runner in RUNNERS:
            for body, diagnostic in (
                ("self.fail('fixture failure')", failed),
                ("raise RuntimeError('fixture error')", failed),
                (
                    (
                        "for i in range(2):\n            with self.subTest(i=i):\n"
                        "                self.assertEqual(i, 0)"
                    ),
                    failed,
                ),
                (
                    "self.skipTest('missing fixture')",
                    (
                        "Unexpected skip: test_example.Example.test_example: "
                        "missing fixture"
                    ),
                ),
            ):
                with self.subTest(runner=runner, body=body):
                    result = self.run_fixture(
                        "import unittest\nclass Example(unittest.TestCase):\n"
                        f"    def test_example(self):\n        {body}\n",
                        allow=True,
                        runner=runner,
                    )
                    self.assertNotEqual(result.returncode, 0, result.stderr)
                    self.assertIn(diagnostic, result.stderr)

    def test_import_errors_fail(self):
        for runner in RUNNERS:
            with self.subTest(runner=runner):
                result = self.run_fixture(
                    "import missing_module_for_runner_test\n", runner=runner
                )
                self.assertNotEqual(result.returncode, 0, result.stderr)

    def test_empty_suite_fails(self):
        for runner in RUNNERS:
            with self.subTest(runner=runner):
                result = self.run_fixture("", allow=True, runner=runner)
                self.assertNotEqual(result.returncode, 0, result.stderr)
                self.assertIn("No tests discovered", result.stderr)

    def test_extra_arguments_reach_pytest_only(self):
        source = (
            "import unittest\nclass Example(unittest.TestCase):\n"
            "    def test_kept(self):\n        pass\n"
            "    def test_dropped(self):\n        self.fail('selected')\n"
        )
        if "pytest" in RUNNERS:
            with tempfile.TemporaryDirectory() as directory:
                Path(directory, "test_example.py").write_text(source)
                result = subprocess.run(
                    [sys.executable, str(RUNNER), directory, "--runner", "pytest"]
                    + ["--", "-k", "kept"],
                    check=False,
                    capture_output=True,
                    text=True,
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run(
                [sys.executable, str(RUNNER), directory, "--runner", "unittest"]
                + ["--", "-k", "kept"],
                check=False,
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 2)
            self.assertIn("require the pytest runner", result.stderr)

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
            for runner in RUNNERS:
                with self.subTest(
                    runner=runner, module=module, method=method, reason=reason
                ):
                    source = (
                        f"import unittest\nclass {class_name}(unittest.TestCase):\n"
                        f"    def {method}(self):\n        self.skipTest({reason!r})\n"
                    )
                    result = self.run_fixture(
                        source, module=module, allow=True, runner=runner
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    strict = self.run_fixture(source, module=module, runner=runner)
                    self.assertNotEqual(strict.returncode, 0, strict.stderr)
                    wrong_reason = self.run_fixture(
                        source.replace(reason, "writable /workspace is required"),
                        module=module,
                        allow=True,
                        runner=runner,
                    )
                    self.assertNotEqual(wrong_reason.returncode, 0, wrong_reason.stderr)
                    wrong_id = self.run_fixture(source, allow=True, runner=runner)
                    self.assertNotEqual(wrong_id.returncode, 0, wrong_id.stderr)
