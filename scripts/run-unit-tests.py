"""Run a pytest suite, rejecting empty suites and unexpected skips."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

try:
    import pytest
except ImportError:  # pragma: no cover - reported by main()
    pytest = None  # type: ignore[assignment]

# Review changes alongside the installed-client tests. A skip for any other
# reason remains a failure.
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
    "test_skopeo.test_skopeo_copies_and_inspects_an_image": {"Not in the base image"},
}


class Outcome:
    """Test count, failed test ids, and skips recorded from pytest."""

    def __init__(self) -> None:
        self.tests_run = 0
        self.failed: list[str] = []
        self.skipped: list[tuple[str, str]] = []
        self.runner_error = False


class PytestCollector:
    """Pytest plugin that records outcomes in the runner-neutral form."""

    def __init__(self, outcome: Outcome) -> None:
        self.outcome = outcome

    @staticmethod
    def node_id(nodeid: str) -> str:
        path, *names = nodeid.split("::")
        return ".".join([Path(path).stem, *(name.split("[")[0] for name in names)])

    # Counting starts, not collected items, also works with pytest-xdist, where
    # only the workers collect.
    def pytest_runtest_logstart(self) -> None:
        self.outcome.tests_run += 1

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        test_id = self.node_id(report.nodeid)
        if report.failed:
            self.outcome.failed.append(test_id)
        # Expected failures (xfail, unittest.expectedFailure) report as skipped.
        elif report.skipped and not hasattr(report, "wasxfail"):
            reason = report.longrepr[2] if isinstance(report.longrepr, tuple) else ""
            self.outcome.skipped.append((test_id, reason.removeprefix("Skipped: ")))


def run_pytest(directory: str, extra: list[str]) -> Outcome:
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


def unexpected_skips(
    skipped: list[tuple[str, str]], allow_missing_clients: bool
) -> list[tuple[str, str]]:
    allowed = MISSING_CLIENT_SKIPS if allow_missing_clients else {}
    return [
        (test_id, reason)
        for test_id, reason in skipped
        if reason not in allowed.get(test_id, set())
    ]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", help="test discovery start directory")
    parser.add_argument(
        "--allow-missing-clients",
        action="store_true",
        help="allow only the tests that need the base image or its agent clients to skip",
    )
    parser.epilog = "Extra pytest arguments follow --, for example: -- -k policy -x"
    # Split at the first -- ourselves: argparse handling of -- after positional
    # arguments differs between Python 3.11 and later versions.
    argv = sys.argv[1:]
    split = argv.index("--") if "--" in argv else len(argv)
    args = parser.parse_args(argv[:split])
    args.pytest_args = argv[split + 1 :]
    if pytest is None:
        print(
            "pytest is not installed; run: python -m pip install -r requirements-dev.txt",
            file=sys.stderr,
        )
        return 2
    outcome = run_pytest(args.directory, args.pytest_args)

    unexpected = unexpected_skips(outcome.skipped, args.allow_missing_clients)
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
