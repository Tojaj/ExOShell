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
from support import POLICY_FILE, ROOT, load_policy_overlay_apply

policy_apply = load_policy_overlay_apply()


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
    def test_sandbox_name_is_required(self) -> None:
        with (
            mock.patch.object(sys, "argv", ["apply.py"]),
            mock.patch.object(sys, "stderr", new_callable=io.StringIO),
        ):
            with self.assertRaises(SystemExit) as error:
                policy_apply.main()
        self.assertEqual(error.exception.code, 2)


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


class RevertBaselineTests(unittest.TestCase):
    def test_explicit_baseline_bypasses_metadata(self) -> None:
        with mock.patch.object(policy_apply.subprocess, "run") as execute:
            self.assertEqual(
                policy_apply.revert_base_file("test", "policy.yaml"),
                Path("policy.yaml"),
            )
            execute.assert_not_called()

    def test_annotation_records_a_source_not_a_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "baseline with spaces=one.yaml"
            path.write_text("network_policies: {first: {}}\n")
            response = mock.Mock(
                returncode=0,
                stdout=json.dumps(
                    {
                        "annotations": {
                            policy_apply.POLICY_SOURCE_ANNOTATION: str(path)
                        },
                    }
                ),
            )
            with mock.patch.object(
                policy_apply.subprocess, "run", return_value=response
            ) as execute:
                baseline = policy_apply.revert_base_file("test", None)
            self.assertEqual(baseline, path)
            self.assertEqual(
                execute.call_args.args[0],
                ["openshell", "sandbox", "get", "test", "-o", "json"],
            )
            path.write_text("network_policies: {updated: {}}\n")
            self.assertEqual(
                policy_apply.load_base_network_policies(baseline), {"updated": {}}
            )

    def test_unreadable_source_requires_override_before_policy_set(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "unreadable.yaml"
            path.write_text("network_policies: {}\n")
            response = mock.Mock(
                returncode=0,
                stdout=json.dumps(
                    {
                        "annotations": {
                            policy_apply.POLICY_SOURCE_ANNOTATION: str(path)
                        },
                    }
                ),
            )
            live = {"network_policies": {"existing": {}}}
            with (
                mock.patch.object(sys, "argv", ["apply.py", "-s", "test", "--revert"]),
                mock.patch.object(policy_apply, "get_live_policy", return_value=live),
                mock.patch.object(
                    policy_apply.subprocess, "run", return_value=response
                ),
                mock.patch.object(
                    Path, "open", side_effect=PermissionError("permission denied")
                ),
                mock.patch.object(policy_apply, "apply_policy") as apply,
            ):
                with self.assertRaisesRegex(
                    SystemExit, "cannot read.*--base-file PATH"
                ):
                    policy_apply.main()
                apply.assert_not_called()

    def test_missing_invalid_or_unavailable_metadata_requires_override(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            link = root / "moved.yaml"
            link.symlink_to(root / "missing.yaml")
            documents = [
                None,
                [],
                {},
                {"annotations": []},
                {"annotations": {}},
                *(
                    {"annotations": {policy_apply.POLICY_SOURCE_ANNOTATION: value}}
                    for value in (
                        None,
                        [],
                        1,
                        "",
                        "relative.yaml",
                        "bad\0path",
                        str(root),
                        str(root / "missing.yaml"),
                        str(link),
                    )
                ),
            ]
            for document in documents:
                with self.subTest(document=document):
                    result = mock.Mock(returncode=0, stdout=json.dumps(document))
                    with mock.patch.object(
                        policy_apply.subprocess, "run", return_value=result
                    ):
                        with self.assertRaisesRegex(
                            policy_apply.PolicyError, "--base-file PATH"
                        ):
                            policy_apply.revert_base_file("test", None)
        for result in (
            mock.Mock(returncode=1, stderr="not found"),
            mock.Mock(returncode=0, stdout="invalid json"),
        ):
            with mock.patch.object(policy_apply.subprocess, "run", return_value=result):
                with self.assertRaisesRegex(
                    policy_apply.PolicyError, "--base-file PATH"
                ):
                    policy_apply.revert_base_file("test", None)


class ExternalPolicyIntegrationTests(unittest.TestCase):
    def test_annotated_revert_from_another_directory_and_normal_apply_skip_lookup(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            baseline = directory / "baseline with spaces=one.yaml"
            baseline.write_text("network_policies: {baseline: {}}\n")
            other = directory / "unrelated"
            other.mkdir()
            (other / ".exoshell.local.toml").write_text("invalid toml [")
            live = {
                "filesystem_policy": {"read_write": ["/live-only"]},
                "landlock": {"compatibility": "best_effort"},
                "process": {"run_as_user": "sandbox"},
                "network_policies": {"temporary_grant": {}},
            }
            binary = directory / "openshell"
            binary.write_text(
                "#!/usr/bin/env python3\nimport json, os, sys\n"
                "if sys.argv[1:] == ['policy', 'get', 'test', '--base', '-o', 'json']:\n"
                "    print(os.environ['LIVE_POLICY'])\n"
                "elif sys.argv[1:] == ['sandbox', 'get', 'test', '-o', 'json']:\n"
                "    with open(os.environ['METADATA_CALL'], 'w') as stream: stream.write('called')\n"
                "    print(os.environ['SANDBOX_METADATA'])\n"
                "else: sys.exit(1)\n"
            )
            binary.chmod(0o755)
            called = directory / "metadata-called"
            environment = {
                **os.environ,
                "PATH": f"{directory}:{os.environ['PATH']}",
                "LIVE_POLICY": json.dumps({"policy": live}),
                "METADATA_CALL": str(called),
                "SANDBOX_METADATA": json.dumps(
                    {
                        "annotations": {
                            policy_apply.POLICY_SOURCE_ANNOTATION: str(baseline)
                        }
                    }
                ),
            }
            command = [
                sys.executable,
                str(ROOT / "policy-overlays/apply.py"),
                "--sandbox",
                "test",
                "--dry-run",
            ]
            result = subprocess.run(
                command,
                check=False,
                cwd=other,
                env=environment,
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(yaml.safe_load(result.stdout), live)
            self.assertFalse(called.exists())
            result = subprocess.run(
                [*command, "--revert"],
                check=False,
                cwd=other,
                env=environment,
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(called.exists())
            final = yaml.safe_load(result.stdout)
            self.assertEqual(final.pop("network_policies"), {"baseline": {}})
            self.assertEqual(
                final,
                {
                    key: value
                    for key, value in live.items()
                    if key != "network_policies"
                },
            )

    def test_explicit_baseline_and_overlay_preserve_live_static_sections(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            live = {
                "filesystem_policy": {"read_write": ["/workspace", "/live-only"]},
                "landlock": {"compatibility": "best_effort"},
                "process": {"run_as_user": "sandbox"},
                "network_policies": {"old_session_grant": {"endpoints": []}},
            }
            live_file = directory / "live.json"
            live_file.write_text(json.dumps({"policy": live}))
            baseline_file = directory / "baseline.yaml"
            baseline_file.write_text(
                yaml.safe_dump(
                    {
                        "filesystem_policy": {"read_write": ["/different"]},
                        "network_policies": {"base": {"endpoints": []}},
                    }
                )
            )
            overlay_file = directory / "external-overlay.yaml"
            overlay_file.write_text("network_policies:\n  extra: {endpoints: []}\n")
            binary = directory / "openshell"
            binary.write_text(
                "#!/usr/bin/env bash\nset -euo pipefail\n"
                '[[ "$*" == "policy get test --base -o json" ]]\n'
                'cat "$LIVE_POLICY"\n'
            )
            binary.chmod(0o755)
            environment = {
                **os.environ,
                "PATH": f"{directory}:{os.environ['PATH']}",
                "LIVE_POLICY": str(live_file),
            }
            result = subprocess.run(
                [
                    sys.executable,
                    str(ROOT / "policy-overlays/apply.py"),
                    "--sandbox",
                    "test",
                    "--base-file",
                    str(baseline_file),
                    "--revert",
                    "--dry-run",
                    str(overlay_file),
                ],
                check=False,
                cwd=directory,
                env=environment,
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            final = yaml.safe_load(result.stdout)
            self.assertEqual(set(final["network_policies"]), {"base", "extra"})
            for key in ("filesystem_policy", "landlock", "process"):
                self.assertEqual(final[key], live[key])


FAKE_OPENSHELL = """#!/usr/bin/env python3
import json, os, shutil, sys
arguments = sys.argv[1:]
if arguments[:2] == ["policy", "get"]:
    sys.stdout.write(os.environ["LIVE_RESPONSE"])
    sys.exit(int(os.environ.get("GET_EXIT", "0")))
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
            "SET_COPY": str(self.copy),
            "SET_LOG": str(self.log),
        }

    def apply(self, *arguments: str, **environment: str):
        return subprocess.run(
            [
                sys.executable,
                str(ROOT / "policy-overlays/apply.py"),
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

    def test_access_and_rules_are_mutually_exclusive(self) -> None:
        policies = {
            "service": {
                "endpoints": [
                    {"host": "example.com", "access": "read-only", "rules": []}
                ]
            }
        }
        with self.assertRaisesRegex(policy_apply.PolicyError, "mutually exclusive"):
            policy_apply.validate_invariants(policies)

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
