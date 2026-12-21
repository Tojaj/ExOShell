from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

import yaml
from support import ROOT, load_module

SCRIPT = ROOT / "src/exoshell/commands/providers_setup.py"
setup = load_module("setup_providers", SCRIPT)

FAKE_OPENSHELL = textwrap.dedent(f"""\
    #!{sys.executable}
    import json, os, sys
    import yaml

    state_path = os.environ["FAKE_STATE"]
    with open(state_path) as stream:
        state = json.load(stream)
    arguments = sys.argv[1:]
    state["calls"].append(arguments)
    code = 0
    if arguments == ["--help"]:
        pass
    elif arguments == ["provider", "profile", "list", "-o", "json"]:
        print(json.dumps({{"profiles": [{{"id": i}} for i in state["imported"]]}}))
    elif arguments[:3] == ["provider", "profile", "lint"]:
        pass
    elif arguments[:3] == ["provider", "profile", "import"]:
        with open(arguments[-1]) as stream:
            state["imported"].append(yaml.safe_load(stream)["id"])
    elif arguments[:4] == ["provider", "list", "-o", "json"]:
        print(json.dumps({{"providers": state["providers"], "next_page_token": ""}}))
    elif arguments[:2] == ["provider", "create"]:
        name = arguments[arguments.index("--name") + 1]
        kind = arguments[arguments.index("--type") + 1]
        state["providers"].append({{"name": name, "type": kind}})
        state["created"].append({{
            "arguments": arguments,
            "environment": {{
                key: os.environ.get(key) for key in state["watched_environment"]
            }},
        }})
    else:
        code = 99
    with open(state_path, "w") as stream:
        json.dump(state, stream)
    sys.exit(code)
""")

PROFILES = {
    "free.yaml": {"id": "exoshell-free-ro"},
    "cred.yaml": {
        "id": "exoshell-cred-cli",
        "credentials": [
            {"name": "api_key", "env_vars": ["CRED_KEY", "CRED_KEY_ALIAS"]},
        ],
    },
    "disco.yaml": {
        "id": "exoshell-disco",
        "discovery": {"credentials": ["disco-token"]},
    },
}


class HelperTests(unittest.TestCase):
    def test_default_instance_name_strips_cli_and_avoids_taken_names(self) -> None:
        for profile_id, taken, expected in (
            ("exoshell-codex-cli", set(), "exoshell-codex"),
            ("exoshell-pypi-packages-ro", set(), "exoshell-pypi-packages-ro"),
            ("exoshell-codex-cli", {"exoshell-codex"}, "exoshell-codex-2"),
            (
                "exoshell-codex-cli",
                {"exoshell-codex", "exoshell-codex-2"},
                "exoshell-codex-3",
            ),
        ):
            with self.subTest(profile_id=profile_id, taken=taken):
                self.assertEqual(
                    setup.default_instance_name(profile_id, taken), expected
                )

    def test_credential_slots_use_aliases_and_skip_unusable_entries(self) -> None:
        profile = {
            "credentials": [
                {"name": "key", "env_vars": ["A", "B"], "description": "Key"},
                {"name": "token"},
                {"name": "", "env_vars": []},
                {"name": "bad", "env_vars": [1, ""]},
                "not a mapping",
            ]
        }
        self.assertEqual(
            setup.credential_slots(profile),
            [("Key", ["A", "B"]), ("token", ["token"])],
        )
        self.assertEqual(setup.credential_slots({}), [])

    def test_discovery_slots_derive_environment_names(self) -> None:
        profile = {
            "discovery": {
                "credentials": [
                    "token",
                    "API_KEY",
                    "refresh-token",
                    {"env_var": "EXPLICIT", "description": "Explicit"},
                    {"name": "named"},
                    "",
                    7,
                ]
            }
        }
        self.assertEqual(
            setup.discovery_slots(profile),
            [
                ("token", ["TOKEN"]),
                ("API_KEY", ["API_KEY"]),
                ("refresh-token", ["refresh_token"]),
                ("Explicit", ["EXPLICIT"]),
                ("named", ["named"]),
            ],
        )
        for profile in ({}, {"discovery": []}, {"discovery": {"credentials": "x"}}):
            with self.subTest(profile=profile):
                self.assertEqual(setup.discovery_slots(profile), [])

    def test_required_defaults_to_true(self) -> None:
        profile = {
            "credentials": [
                {"name": "optional", "required": False},
                {"name": "needed", "description": "Needed"},
            ]
        }
        self.assertFalse(setup.is_required(profile, "optional"))
        self.assertTrue(setup.is_required(profile, "Needed"))
        self.assertTrue(setup.is_required(profile, "unknown"))

    def test_load_profiles_skips_invalid_files_and_duplicates(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            (directory / "a.yaml").write_text("id: first\n")
            (directory / "b.yaml").write_text("id: first\n")
            (directory / "c.yaml").write_text("id: [\n")
            (directory / "d.yaml").write_text("name: no-id\n")
            (directory / "e.txt").write_text("id: ignored\n")
            with mock.patch.object(sys, "stderr", new_callable=io.StringIO) as stderr:
                profiles = setup.load_profiles(directory)
            self.assertEqual(list(profiles), ["first"])
            self.assertEqual(profiles["first"]["path"], directory / "a.yaml")
            for name in ("b.yaml", "c.yaml", "d.yaml"):
                self.assertIn(name, stderr.getvalue())
            with (
                mock.patch.object(sys, "stderr", new_callable=io.StringIO),
                self.assertRaises(SystemExit),
            ):
                setup.load_profiles(directory / "missing")

    def test_every_shipped_profile_has_a_usable_create_mode(self) -> None:
        profiles = setup.load_profiles(ROOT / "provider-profiles")
        self.assertEqual(
            len(profiles), len(list((ROOT / "provider-profiles").glob("*.yaml")))
        )
        for profile_id, entry in profiles.items():
            profile = entry["profile"]
            with self.subTest(profile=profile_id):
                if profile.get("credentials"):
                    slots = setup.credential_slots(profile)
                    self.assertEqual(len(slots), len(profile["credentials"]))
                    for _, env_vars in slots:
                        self.assertTrue(all(name.strip() for name in env_vars))
                elif profile.get("discovery"):
                    self.assertTrue(setup.discovery_slots(profile))

    def test_imported_profiles_from_json_shapes_and_text_table(self) -> None:
        for stdout, expected in (
            ('{"profiles": [{"id": "a"}, {"name": "b"}]}', {"a", "b"}),
            ('["a", {"profile_id": "b"}]', {"a", "b"}),
            ('{"a": {"id": "a"}, "b": {"id": "b"}}', {"a", "b"}),
        ):
            with (
                self.subTest(stdout=stdout),
                mock.patch.object(
                    setup.subprocess,
                    "run",
                    return_value=mock.Mock(returncode=0, stdout=stdout),
                ),
            ):
                self.assertEqual(setup.list_imported_profiles(), expected)
        table = mock.Mock(returncode=0, stdout="ID  NAME\na  A\n\nb  B\n")
        with mock.patch.object(
            setup.subprocess,
            "run",
            side_effect=[mock.Mock(returncode=1, stdout=""), table],
        ):
            self.assertEqual(setup.list_imported_profiles(), {"a", "b"})

    def test_list_providers_follows_pages_and_rejects_loops(self) -> None:
        def page(providers, token):
            return mock.Mock(
                stdout=json.dumps({"providers": providers, "next_page_token": token})
            )

        first = [{"name": "one", "type": "t"}]
        second = [{"name": "two", "type": "t"}]
        with mock.patch.object(
            setup.subprocess, "run", side_effect=[page(first, "n"), page(second, "")]
        ) as execute:
            self.assertEqual(setup.list_providers(), first + second)
        self.assertEqual(execute.call_args.args[0][-2:], ["--page-token", "n"])
        with (
            mock.patch.object(
                setup.subprocess,
                "run",
                side_effect=[page(first, "n"), page(second, "n")],
            ),
            self.assertRaises(ValueError),
        ):
            setup.list_providers()
        with (
            mock.patch.object(
                setup.subprocess, "run", return_value=page([{"name": 1}], "")
            ),
            self.assertRaises(TypeError),
        ):
            setup.list_providers()


class NonInteractiveRunTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.profiles = self.directory / "profiles"
        self.profiles.mkdir()
        for name, profile in PROFILES.items():
            (self.profiles / name).write_text(yaml.safe_dump(profile))
        binary = self.directory / "bin/openshell"
        binary.parent.mkdir()
        binary.write_text(FAKE_OPENSHELL)
        binary.chmod(0o755)
        self.state_path = self.directory / "state.json"
        self.write_state(imported=[], providers=[])

    def write_state(self, *, imported, providers) -> None:
        self.state_path.write_text(
            json.dumps(
                {
                    "imported": imported,
                    "providers": providers,
                    "calls": [],
                    "created": [],
                    "watched_environment": [
                        "CRED_KEY",
                        "CRED_KEY_ALIAS",
                        "disco_token",
                    ],
                }
            )
        )

    @property
    def state(self) -> dict:
        return json.loads(self.state_path.read_text())

    def run_setup(self, *arguments: str, stdin=subprocess.DEVNULL, **environment):
        base = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith(("CRED_", "disco_"))
        }
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--profile-dir", str(self.profiles)]
            + list(arguments),
            check=False,
            stdin=stdin,
            capture_output=True,
            text=True,
            env={
                **base,
                "PATH": f"{self.directory / 'bin'}:{os.environ['PATH']}",
                "FAKE_STATE": str(self.state_path),
                "PYTHONPATH": str(ROOT / "src"),
                **environment,
            },
        )

    def test_requires_a_terminal_or_yes(self) -> None:
        result = self.run_setup()
        self.assertEqual(result.returncode, 1)
        self.assertIn("pass --yes", result.stderr)
        self.assertEqual(self.state["calls"], [["--help"]])

    def test_yes_imports_missing_profiles_after_lint(self) -> None:
        self.write_state(imported=["exoshell-free-ro"], providers=[])
        result = self.run_setup("--yes", "--only-import")
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = self.state["calls"]
        actions = [call[2] for call in calls if call[:2] == ["provider", "profile"]]
        self.assertEqual(
            actions, ["list", "lint", "import", "lint", "import"], result.stdout
        )
        imported = [Path(call[-1]).name for call in calls if call[2:3] == ["import"]]
        self.assertEqual(imported, ["cred.yaml", "disco.yaml"])
        self.assertEqual(
            sorted(self.state["imported"]),
            ["exoshell-cred-cli", "exoshell-disco", "exoshell-free-ro"],
        )
        self.assertEqual(self.state["created"], [])

    def test_yes_creates_each_kind_of_provider(self) -> None:
        result = self.run_setup(
            "--yes",
            CRED_KEY="secret-value",
            disco_token="discovered-value",  # noqa: S106
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("secret-value", result.stdout + result.stderr)
        created = {
            entry["arguments"][entry["arguments"].index("--type") + 1]: entry
            for entry in self.state["created"]
        }
        self.assertEqual(
            created["exoshell-free-ro"]["arguments"],
            [
                "provider",
                "create",
                "--name",
                "exoshell-free-ro",
                "--type",
                "exoshell-free-ro",
            ],
        )
        self.assertEqual(
            created["exoshell-cred-cli"]["arguments"],
            [
                "provider",
                "create",
                "--name",
                "exoshell-cred",
                "--type",
                "exoshell-cred-cli",
                "--credential",
                "CRED_KEY",
            ],
        )
        self.assertEqual(
            created["exoshell-cred-cli"]["environment"]["CRED_KEY"], "secret-value"
        )
        self.assertEqual(
            created["exoshell-disco"]["arguments"][-1:], ["--from-existing"]
        )
        self.assertEqual(
            created["exoshell-disco"]["environment"]["disco_token"],
            "discovered-value",
        )

    def test_yes_skips_existing_instances_and_missing_credentials(self) -> None:
        self.write_state(
            imported=["exoshell-free-ro", "exoshell-cred-cli", "exoshell-disco"],
            providers=[{"name": "registry", "type": "exoshell-free-ro"}],
        )
        result = self.run_setup("--yes", "--only-create")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn(
            "exoshell-free-ro already has instance(s): registry", result.stdout
        )
        self.assertIn("exoshell-cred-cli needs credentials", result.stdout)
        kinds = [
            entry["arguments"][entry["arguments"].index("--type") + 1]
            for entry in self.state["created"]
        ]
        self.assertEqual(kinds, ["exoshell-disco"])

    def test_selected_ids_limit_the_run(self) -> None:
        result = self.run_setup("--yes", "exoshell-free-ro", "unknown-profile")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("no local definition for: unknown-profile", result.stderr)
        self.assertEqual(self.state["imported"], ["exoshell-free-ro"])
        self.assertEqual(len(self.state["created"]), 1)


if __name__ == "__main__":
    unittest.main()
