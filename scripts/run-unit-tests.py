"""Run a test suite, rejecting empty suites and unexpected skips.

Tests are written with unittest and run with pytest when it is installed.
Without pytest (for example in a sandbox without PyPI access) the same
suite runs with the standard-library unittest runner.
"""

from __future__ import annotations

import argparse
import sys
import unittest
from pathlib import Path

# Review changes alongside the installed-client tests. A skip for any other
# reason (including a missing writable workspace) remains a failure.
MISSING_CLIENT_SKIPS = {
    "test_atlassian_mcp_startup.InstalledClientTests."
    "test_codex_accepts_managed_override_after_conflicting_cli_value": {
        "Codex is not installed"
    },
    "test_atlassian_mcp_startup.InstalledClientTests."
    "test_opencode_runtime_override_wins_over_image_and_inline_settings": {
        "OpenCode is not installed",
        "OpenCode v2 is not installed",
    },
    "test_atlassian_mcp_startup.InstalledClientTests."
    "test_claude_connects_when_enabled_and_blocks_project_entry_when_disabled": {
        "Claude Code is not installed"
    },
    "test_codex_auth_startup.CodexAuthStartupTests."
    "test_installed_codex_caches_and_refreshes_provider_placeholder": {
        "Codex is not installed"
    },
    "test_skills.SkillTests."
    "test_installed_claude_discovers_skill_through_directory_symlink": {
        "Claude Code is not installed"
    },
}


class Outcome:
    """Runner-neutral result: test count, failed test ids, and skips."""

    def __init__(self) -> None:
        self.tests_run = 0
        self.failed: list[str] = []
        self.skipped: list[tuple[str, str]] = []
        self.runner_error = False


def unittest_id(test_id: str) -> str:
    """Strip a package prefix so ids match `module.Class.method`."""
    parts = test_id.split(".")
    return ".".join(parts[-3:]) if len(parts) > 3 else test_id


def run_unittest(directory: str) -> Outcome:
    suite = unittest.defaultTestLoader.discover(directory)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    outcome = Outcome()
    outcome.tests_run = result.testsRun
    outcome.failed = [test.id() for test, _ in result.failures + result.errors]
    outcome.skipped = [(unittest_id(test.id()), why) for test, why in result.skipped]
    return outcome


class PytestCollector:
    """Pytest plugin that records outcomes in the runner-neutral form."""

    def __init__(self, outcome: Outcome) -> None:
        self.outcome = outcome

    @staticmethod
    def node_id(nodeid: str) -> str:
        path, *names = nodeid.split("::")
        return ".".join([Path(path).stem, *(name.split("[")[0] for name in names)])

    def pytest_collection_finish(self, session) -> None:
        self.outcome.tests_run = len(session.items)

    def pytest_runtest_logreport(self, report) -> None:
        test_id = self.node_id(report.nodeid)
        if report.failed:
            self.outcome.failed.append(test_id)
        elif report.skipped:
            reason = report.longrepr[2] if isinstance(report.longrepr, tuple) else ""
            self.outcome.skipped.append((test_id, reason.removeprefix("Skipped: ")))


def run_pytest(directory: str, extra: list[str]) -> Outcome:
    import pytest

    outcome = Outcome()
    # Avoid writing .pytest_cache into the shared workspace.
    code = pytest.main(
        ["-p", "no:cacheprovider", "-rfEs", directory, *extra],
        plugins=[PytestCollector(outcome)],
    )
    # 0 = passed, 1 = failures, 5 = nothing collected; anything else is a usage,
    # collection or internal error that the recorded outcomes may not show.
    outcome.runner_error = code not in (0, 1, 5)
    return outcome


def pytest_available() -> bool:
    try:
        import pytest  # noqa: F401
    except ImportError:
        return False
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", help="test discovery start directory")
    parser.add_argument(
        "--allow-missing-clients",
        action="store_true",
        help="allow only the five installed-agent tests to skip for missing clients",
    )
    parser.add_argument(
        "--runner",
        choices=("auto", "pytest", "unittest"),
        default="auto",
        help="test runner; auto uses pytest when installed (default: auto)",
    )
    parser.epilog = "Extra pytest arguments follow --, for example: -- -k policy -x"
    # Split at the first -- ourselves: argparse handling of -- after positional
    # arguments differs between Python 3.11 and later versions.
    argv = sys.argv[1:]
    split = argv.index("--") if "--" in argv else len(argv)
    args = parser.parse_args(argv[:split])
    args.pytest_args = argv[split + 1 :]
    runner = args.runner
    if runner == "auto":
        runner = "pytest" if pytest_available() else "unittest"
        if runner == "unittest":
            print("pytest is not installed; using unittest", file=sys.stderr)
    if runner == "unittest" and args.pytest_args:
        parser.error("extra arguments require the pytest runner")

    if runner == "pytest":
        outcome = run_pytest(args.directory, args.pytest_args)
    else:
        outcome = run_unittest(args.directory)

    allowed = MISSING_CLIENT_SKIPS if args.allow_missing_clients else {}
    unexpected = [
        (test_id, reason)
        for test_id, reason in outcome.skipped
        if reason not in allowed.get(test_id, set())
    ]
    for test_id in outcome.failed:
        print(f"Test failed: {test_id}", file=sys.stderr)
    for test_id, reason in unexpected:
        print(f"Unexpected skip: {test_id}: {reason}", file=sys.stderr)
    if outcome.runner_error:
        print("Test runner reported an error", file=sys.stderr)
    if outcome.tests_run == 0:
        print("No tests discovered", file=sys.stderr)
    return int(
        bool(outcome.failed)
        or bool(unexpected)
        or outcome.runner_error
        or outcome.tests_run == 0
    )


if __name__ == "__main__":
    raise SystemExit(main())
