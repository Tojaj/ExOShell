from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from support import ROOT

from exoshell.providers import definitions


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
                    definitions.default_instance_name(profile_id, taken), expected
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
            definitions.credential_slots(profile),
            [("Key", ["A", "B"]), ("token", ["token"])],
        )
        self.assertEqual(definitions.credential_slots({}), [])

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
            definitions.discovery_slots(profile),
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
                self.assertEqual(definitions.discovery_slots(profile), [])

    def test_required_defaults_to_true(self) -> None:
        profile = {
            "credentials": [
                {"name": "optional", "required": False},
                {"name": "needed", "description": "Needed"},
            ]
        }
        self.assertFalse(definitions.is_required(profile, "optional"))
        self.assertTrue(definitions.is_required(profile, "Needed"))
        self.assertTrue(definitions.is_required(profile, "unknown"))

    def test_load_profiles_skips_invalid_files_and_duplicates(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            (directory / "a.yaml").write_text("id: first\n")
            (directory / "b.yaml").write_text("id: first\n")
            (directory / "c.yaml").write_text("id: [\n")
            (directory / "d.yaml").write_text("name: no-id\n")
            (directory / "e.txt").write_text("id: ignored\n")
            warnings: list[str] = []
            profiles = definitions.load_profiles(directory, warnings.append)
            self.assertEqual(list(profiles), ["first"])
            self.assertEqual(profiles["first"].path, directory / "a.yaml")
            for name in ("b.yaml", "c.yaml", "d.yaml"):
                self.assertTrue(any(name in w for w in warnings), name)
            with self.assertRaises(definitions.DefinitionError):
                definitions.load_profiles(directory / "missing")

    def test_every_shipped_profile_has_a_usable_create_mode(self) -> None:
        profiles = definitions.load_profiles(ROOT / "provider-profiles")
        self.assertEqual(
            len(profiles), len(list((ROOT / "provider-profiles").glob("*.yaml")))
        )
        for profile_id, entry in profiles.items():
            profile = entry.profile
            with self.subTest(profile=profile_id):
                if profile.get("credentials"):
                    slots = definitions.credential_slots(profile)
                    self.assertEqual(len(slots), len(profile["credentials"]))
                    for _, env_vars in slots:
                        self.assertTrue(all(name.strip() for name in env_vars))
                elif profile.get("discovery"):
                    self.assertTrue(definitions.discovery_slots(profile))


if __name__ == "__main__":
    unittest.main()
