from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml
from support import POLICY_FILE, ROOT

from exoshell import completion
from exoshell.commands import policy_apply


def endpoint(host: str, path: str, **extra: object) -> dict[str, object]:
    return {"host": host, "port": 443, "path": path, "protocol": "graphql", **extra}


class ShippedOverlayTests(unittest.TestCase):
    def test_each_shipped_overlay_composes_with_the_baseline_policy(self) -> None:
        overlays = sorted((ROOT / "policy-overlays").glob("*.yaml"))
        self.assertTrue(overlays)
        base = policy_apply.load_base_network_policies(POLICY_FILE)
        for path in overlays:
            with self.subTest(overlay=path.name):
                self.assertEqual(policy_apply.resolve_overlay(path.stem), path)
                overlay = policy_apply.load_overlay(path)
                composed = policy_apply.compose_network_policies(
                    base, [(path, overlay)]
                )
                policy_apply.validate_invariants(composed)
                for key, entry in overlay.items():
                    self.assertEqual(composed[key], entry)


class CommandLineTests(unittest.TestCase):
    def test_sandbox_and_something_to_do_are_required(self) -> None:
        for arguments in ([], ["-s", "x"], ["-s", "x", "-b", "f", "github-push"]):
            with (
                self.subTest(arguments=arguments),
                mock.patch.object(sys, "stderr", new_callable=io.StringIO),
                self.assertRaises(SystemExit) as error,
            ):
                policy_apply.main(arguments)
            self.assertEqual(error.exception.code, 2)

    def test_missing_openshell_is_reported(self) -> None:
        with (
            mock.patch.object(subprocess, "run", side_effect=FileNotFoundError),
            mock.patch.object(sys, "stderr", new_callable=io.StringIO) as stderr,
        ):
            self.assertEqual(policy_apply.main(["-s", "x", "--revert"]), 1)
        self.assertIn("CLI not found", stderr.getvalue())

    def test_overlay_names_complete(self) -> None:
        self.assertIn("github-push", completion.candidates(["policy", "apply", "git"]))


class OverlayResolutionTests(unittest.TestCase):
    def test_resolves_bare_name_and_explicit_path(self) -> None:
        self.assertEqual(
            policy_apply.resolve_overlay("github-push"),
            ROOT / "policy-overlays" / "github-push.yaml",
        )
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "custom.yaml"
            path.write_text("network_policies: {}\n")
            self.assertEqual(policy_apply.resolve_overlay(str(path)), path)


FAKE_OPENSHELL = """#!/usr/bin/env python3
import json, os, shutil, sys
arguments = sys.argv[1:]
if arguments[:2] == ["policy", "get"]:
    assert arguments[3:] in (
        ["--base", "-o", "json"], ["--rev", "1", "--base", "-o", "json"]
    ), arguments
    first = "--rev" in arguments
    sys.stdout.write(os.environ["FIRST_RESPONSE" if first else "LIVE_RESPONSE"])
    sys.exit(int(os.environ.get("GET_EXIT", "0")))
if arguments[:2] == ["policy", "lint"]:
    print("lint detail", file=sys.stderr)
    sys.exit(int(os.environ.get("LINT_EXIT", "0")))
if arguments[:2] == ["policy", "set"]:
    path = arguments[arguments.index("--policy") + 1]
    shutil.copy(path, os.environ["SET_COPY"])
    with open(os.environ["SET_LOG"], "w") as stream:
        json.dump(arguments, stream)
    sys.exit(int(os.environ.get("SET_EXIT", "0")))
sys.exit(99)
"""


LIVE_POLICY = {
    "filesystem_policy": {"read_write": ["/live-only"]},
    "process": {"run_as_user": "sandbox"},
    "network_policies": {"existing": {"endpoints": []}},
}


FIRST_POLICY = {
    "filesystem_policy": {"read_write": ["/first-only"]},
    "network_policies": {"original": {"endpoints": []}},
}


class PolicySetTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        binary = self.directory / "openshell"
        binary.write_text(FAKE_OPENSHELL)
        binary.chmod(0o755)
        self.copy = self.directory / "applied.yaml"
        self.log = self.directory / "set.json"
        self.overlay = self.directory / "overlay.yaml"
        self.overlay.write_text("network_policies:\n  extra: {endpoints: []}\n")
        self.environment = {
            **os.environ,
            "PATH": f"{self.directory}:{os.environ['PATH']}",
            "LIVE_RESPONSE": json.dumps({"policy": LIVE_POLICY}),
            "FIRST_RESPONSE": json.dumps({"policy": FIRST_POLICY}),
            "PYTHONPATH": str(ROOT / "src"),
            "SET_COPY": str(self.copy),
            "SET_LOG": str(self.log),
        }

    def apply(self, *arguments: str, **environment: str):
        return subprocess.run(
            [
                sys.executable,
                "-m",
                "exoshell",
                "policy",
                "apply",
                "--sandbox",
                "test sandbox",
                *arguments,
            ],
            check=False,
            cwd=self.directory,
            env={**self.environment, **environment},
            capture_output=True,
            text=True,
        )

    def test_applies_composed_policy_and_removes_temporary_file(self) -> None:
        result = self.apply(str(self.overlay))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Policy applied to sandbox 'test sandbox'.", result.stderr)
        arguments = json.loads(self.log.read_text())
        policy_file = arguments[arguments.index("--policy") + 1]
        self.assertEqual(
            arguments,
            [
                "policy",
                "set",
                "test sandbox",
                "--policy",
                policy_file,
                "--wait",
                "--timeout",
                "60",
            ],
        )
        self.assertFalse(Path(policy_file).exists())
        applied = yaml.safe_load(self.copy.read_text())
        self.assertEqual(set(applied["network_policies"]), {"existing", "extra"})
        for key in ("filesystem_policy", "process"):
            self.assertEqual(applied[key], LIVE_POLICY[key])

    def test_wait_options_are_forwarded(self) -> None:
        result = self.apply("--timeout", "5", str(self.overlay))
        self.assertEqual(result.returncode, 0, result.stderr)
        arguments = json.loads(self.log.read_text())
        self.assertIn("--wait", arguments)
        self.assertEqual(arguments[arguments.index("--timeout") + 1], "5")
        result = self.apply("--no-wait", str(self.overlay))
        self.assertEqual(result.returncode, 0, result.stderr)
        arguments = json.loads(self.log.read_text())
        self.assertNotIn("--wait", arguments)
        self.assertNotIn("--timeout", arguments)

    def test_failed_set_returns_its_exit_status_and_cleans_up(self) -> None:
        result = self.apply(str(self.overlay), SET_EXIT="7")
        self.assertEqual(result.returncode, 7)
        self.assertNotIn("Policy applied", result.stderr)
        arguments = json.loads(self.log.read_text())
        self.assertFalse(Path(arguments[arguments.index("--policy") + 1]).exists())

    def test_dry_run_and_invalid_overlays_never_set_policy(self) -> None:
        bad = self.directory / "bad.yaml"
        bad.write_text("network_policies: []\n")
        for arguments in (["--dry-run", str(self.overlay)], [str(bad)]):
            with self.subTest(arguments=arguments):
                result = self.apply(*arguments)
                self.assertEqual(result.returncode == 0, "--dry-run" in arguments)
                self.assertFalse(self.log.exists())

    def test_revert_restores_the_first_revision_and_keeps_live_static_sections(
        self,
    ) -> None:
        for arguments, expected in (
            ([], {"original"}),
            ([str(self.overlay)], {"original", "extra"}),
        ):
            with self.subTest(arguments=arguments):
                result = self.apply("--revert", *arguments)
                self.assertEqual(result.returncode, 0, result.stderr)
                applied = yaml.safe_load(self.copy.read_text())
                self.assertEqual(set(applied["network_policies"]), expected)
                for key in ("filesystem_policy", "process"):
                    self.assertEqual(applied[key], LIVE_POLICY[key])
                self.assertIn("- existing", result.stderr)

    def test_revert_to_a_file_does_not_read_the_first_revision(self) -> None:
        baseline = self.directory / "baseline.yaml"
        baseline.write_text("network_policies: {from_file: {}}\n")
        result = self.apply(
            "--revert", "--base-file", str(baseline), FIRST_RESPONSE="not json"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        applied = yaml.safe_load(self.copy.read_text())
        self.assertEqual(set(applied["network_policies"]), {"from_file"})

    def test_unavailable_first_revision_asks_for_a_file(self) -> None:
        # OpenShell prints nothing and exits 0 when a revision does not exist.
        result = self.apply("--revert", FIRST_RESPONSE="")
        self.assertEqual(result.returncode, 1)
        self.assertIn("--base-file PATH", result.stderr)
        self.assertFalse(self.log.exists())

    def test_rejected_lint_stops_before_set_and_dry_run_output(self) -> None:
        for option in ("--no-wait", "--dry-run"):
            with self.subTest(option=option):
                result = self.apply(option, str(self.overlay), LINT_EXIT="1")
                self.assertEqual(result.returncode, 1)
                self.assertIn("lint detail", result.stderr)
                self.assertEqual(result.stdout, "")
                self.assertFalse(self.log.exists())

    def test_live_policy_errors_stop_before_set(self) -> None:
        for response, exit_code, message in (
            ("", "3", "openshell policy get failed"),
            ("not json", "0", "returned invalid JSON"),
            ('{"other": {}}', "0", "returned invalid JSON"),
            ('{"policy": []}', "0", "non-mapping policy"),
        ):
            with self.subTest(response=response, exit_code=exit_code):
                result = self.apply(
                    str(self.overlay), LIVE_RESPONSE=response, GET_EXIT=exit_code
                )
                self.assertEqual(result.returncode, 1)
                self.assertIn(message, result.stderr)
                self.assertFalse(self.log.exists())


class OverlayCompositionTests(unittest.TestCase):
    def test_collision_replaces_complete_entry(self) -> None:
        base = {
            "service": {
                "name": "old",
                "endpoints": [{"host": "old.example.com"}],
                "binaries": [{"path": "/usr/bin/old"}],
                "future_sensitive_field": "must not survive",
            }
        }
        replacement = {"service": {"endpoints": [{"host": "new.example.com"}]}}
        composed = policy_apply.compose_network_policies(
            base, [(Path("replacement.yaml"), replacement)]
        )
        self.assertEqual(composed["service"], replacement["service"])

    def test_distinct_entries_compose(self) -> None:
        base = {"base": {"endpoints": []}}
        overlay = {"extra": {"binaries": []}}
        composed = policy_apply.compose_network_policies(
            base, [(Path("extra.yaml"), overlay)]
        )
        self.assertEqual(set(composed), {"base", "extra"})

    def test_duplicate_overlay_key_is_rejected(self) -> None:
        overlays = [
            (Path("first.yaml"), {"same": {}}),
            (Path("second.yaml"), {"same": {}}),
        ]
        with self.assertRaisesRegex(policy_apply.PolicyError, "appears in both"):
            policy_apply.compose_network_policies({}, overlays)

    def test_gitlab_only_composition_does_not_require_github(self) -> None:
        base = {"gitlab": {"endpoints": [endpoint("gitlab.com", "/api/graphql")]}}
        policy_apply.validate_invariants(
            policy_apply.compose_network_policies(base, [])
        )

    def test_host_specific_gitlab_overlay_replaces_its_matching_baseline_key(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            base_path = directory / "policy.yaml"
            base_path.write_text(
                "network_policies:\n  gitlab_example_graphql:\n"
                "    endpoints:\n      - host: gitlab.example.com\n"
                "        port: 443\n        path: /api/graphql\n"
                "        protocol: graphql\n        access: read-only\n"
            )
            overlay_path = directory / "overlay.yaml"
            overlay_path.write_text(
                "network_policies:\n  gitlab_example_graphql:\n"
                "    endpoints:\n      - host: gitlab.example.com\n"
                "        port: 443\n        path: /api/graphql\n"
                "        protocol: graphql\n"
                "        rules:\n          - allow: {operation_type: query}\n"
            )
            base = policy_apply.load_base_network_policies(base_path)
            resolved = policy_apply.resolve_overlay(str(overlay_path))
            overlay = policy_apply.load_overlay(resolved)
            composed = policy_apply.compose_network_policies(
                base, [(resolved, overlay)]
            )
            self.assertEqual(
                composed["gitlab_example_graphql"], overlay["gitlab_example_graphql"]
            )
            policy_apply.validate_invariants(composed)

    def test_revert_diff_compares_live_state_to_final_state(self) -> None:
        live = {"base": {}, "active_overlay": {}}
        final = {"base": {}}
        self.assertEqual(
            policy_apply.summarise_diff(live, final), ["  - active_overlay"]
        )


class OverlayValidationTests(unittest.TestCase):
    def write_overlay(self, content: str) -> Path:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        path = Path(temporary.name) / "overlay.yaml"
        path.write_text(content)
        return path

    def test_duplicate_yaml_keys_are_rejected(self) -> None:
        path = self.write_overlay("network_policies:\n  service: {}\n  service: {}\n")
        with self.assertRaisesRegex(
            policy_apply.PolicyError, "duplicate YAML key 'service'"
        ):
            policy_apply.load_overlay(path)

    def test_malformed_overlay_shapes_are_rejected(self) -> None:
        cases = {
            "non-mapping-root": "- network_policies\n",
            "extra-root-key": "network_policies: {}\nother: {}\n",
            "non-mapping-policies": "network_policies: []\n",
            "non-mapping-entry": "network_policies:\n  service: []\n",
            "non-list-endpoints": "network_policies:\n  service:\n    endpoints: {}\n",
            "non-list-binaries": "network_policies:\n  service:\n    binaries: {}\n",
        }
        for name, content in cases.items():
            with self.subTest(name=name):
                with self.assertRaises(policy_apply.PolicyError):
                    policy_apply.load_overlay(self.write_overlay(content))

    def test_reserved_policy_key_is_rejected(self) -> None:
        path = self.write_overlay("network_policies:\n  _provider_api: {}\n")
        with self.assertRaisesRegex(policy_apply.PolicyError, "reserved policy keys"):
            policy_apply.load_overlay(path)

    def test_non_string_policy_key_is_rejected(self) -> None:
        path = self.write_overlay("network_policies:\n  7: {}\n")
        with self.assertRaisesRegex(policy_apply.PolicyError, "keys must be strings"):
            policy_apply.load_overlay(path)

    def test_duplicate_graphql_selectors_are_rejected(self) -> None:
        github_ports = {
            "host": "api.github.com",
            "ports": [443],
            "path": "/graphql",
            "protocol": "graphql",
        }
        cases = {
            "github": {
                "first": {"endpoints": [endpoint("api.github.com", "/graphql")]},
                "second": {"endpoints": [github_ports]},
            },
            "gitlab-per-host": {
                "first": {"endpoints": [endpoint("gitlab.com", "/api/graphql")]},
                "second": {"endpoints": [endpoint("gitlab.com", "/api/graphql")]},
            },
        }
        for name, policies in cases.items():
            with self.subTest(name=name):
                with self.assertRaisesRegex(
                    policy_apply.PolicyError, "duplicate GraphQL selector"
                ):
                    policy_apply.validate_invariants(policies)


if __name__ == "__main__":
    unittest.main()
