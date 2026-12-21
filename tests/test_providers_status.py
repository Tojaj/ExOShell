from __future__ import annotations

import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from exoshell import completion
from exoshell.commands import doctor, providers_status
from exoshell.providers import status
from exoshell.providers.definitions import Definition
from exoshell.providers.gateway import GatewayError, Instance, OpenShellMissing

GITHUB = {
    "id": "exoshell-github-cli",
    "description": "GitHub.",
    "endpoints": [{"host": "api.github.com", "port": 443, "access": "read-only"}],
    "binaries": ["/usr/bin/gh"],
    "credentials": [
        {"name": "token", "env_vars": ["GH_TOKEN", "GITHUB_TOKEN"], "required": True}
    ],
}
FREE = {
    "id": "exoshell-pypi-ro",
    "description": "PyPI.",
    "endpoints": [{"host": "pypi.org", "port": 443, "access": "read-only"}],
    "binaries": ["/usr/bin/pip"],
}
GWS = {
    "id": "exoshell-gws-cli",
    "description": "GWS.",
    "endpoints": [],
    "binaries": [],
    "credentials": [
        {"name": "refresh", "env_vars": ["GWS_REFRESH_TOKEN"], "required": True},
        {"name": "extra", "env_vars": ["GWS_EXTRA"], "required": False},
    ],
}
UNUSED = {**FREE, "id": "exoshell-unused", "description": "Unused."}


def defs() -> dict[str, Definition]:
    return {
        p["id"]: Definition(Path(f"{p['id']}.yaml"), p)
        for p in (GITHUB, FREE, GWS, UNUSED)
    }


class FakeGateway:
    """Stands in for Gateway: imported profiles, instances and live exports."""

    def __init__(
        self, live: dict, instances: list[Instance], broken: set[str] = frozenset()
    ) -> None:
        self.live = live
        self._instances = instances
        self.broken = broken

    def imported_profile_ids(self) -> set[str]:
        return set(self.live)

    def instances(self) -> list[Instance]:
        return self._instances

    def export_profile(self, profile_id: str) -> dict:
        if profile_id in self.broken:
            raise GatewayError("could not export")
        return self.live[profile_id]


def gateway() -> FakeGateway:
    stale = {**GITHUB, "description": "Old."}
    return FakeGateway(
        {
            "exoshell-github-cli": stale,
            "exoshell-gws-cli": GWS,
            "exoshell-pypi-ro": FREE,
            "custom-profile": {"id": "custom-profile"},
        },
        [
            Instance("work-forge", "exoshell-github-cli", ["GH_TOKEN", "GITHUB_TOKEN"]),
            Instance("mail", "exoshell-gws-cli", []),
            Instance("mail-2", "exoshell-gws-cli", ["GWS_REFRESH_TOKEN"]),
            Instance("mine", "custom-profile", ["X"]),
        ],
    )


class StatusModelTests(unittest.TestCase):
    def rows(self, **options) -> dict[str, status.ProfileStatus]:
        built = status.build_status(gateway(), defs(), **options)
        self.built = built
        return {p.id: p for p in built.profiles}

    def test_default_rows_hide_unused_and_custom_profiles(self) -> None:
        rows = self.rows()
        self.assertEqual(
            sorted(rows),
            ["exoshell-github-cli", "exoshell-gws-cli", "exoshell-pypi-ro"],
        )
        self.assertEqual(self.built.hidden, 2)  # exoshell-unused and custom
        self.assertEqual(rows["exoshell-github-cli"].state, status.STALE)
        self.assertEqual(rows["exoshell-gws-cli"].state, status.UP_TO_DATE)
        self.assertEqual(rows["exoshell-pypi-ro"].instances, [])

    def test_all_adds_unused_and_custom(self) -> None:
        rows = self.rows(show_all=True)
        self.assertEqual(rows["exoshell-unused"].state, status.NOT_IMPORTED)
        self.assertEqual(rows["custom-profile"].state, status.CUSTOM)
        self.assertEqual(rows["custom-profile"].instances[0].credentials, "unmanaged")
        self.assertEqual(self.built.hidden, 0)

    def test_selection_matches_profile_ids_and_instance_names(self) -> None:
        self.assertEqual(list(self.rows(selection=["mail"])), ["exoshell-gws-cli"])
        self.assertEqual(
            list(self.rows(selection=["exoshell-unused"])), ["exoshell-unused"]
        )

    def test_credentials_per_instance(self) -> None:
        by_name = {i.name: i for p in self.rows().values() for i in p.instances}
        self.assertEqual(by_name["work-forge"].credentials, status.CRED_OK)
        self.assertEqual(by_name["mail"].text, "missing GWS_REFRESH_TOKEN")
        self.assertEqual(by_name["mail-2"].credentials, status.CRED_OK)

    def test_credential_free_instance_needs_none(self) -> None:
        got = status.instance_credentials(
            Instance("r", "exoshell-pypi-ro", []), defs()["exoshell-pypi-ro"]
        )
        self.assertEqual(got.text, "none needed")

    def test_next_actions_and_summary(self) -> None:
        self.rows()
        commands = [a.command for a in self.built.next]
        self.assertEqual(
            commands,
            [
                status.CMD_SYNC,
                f"{status.CMD_ROTATE} mail",
                f"{status.CMD_ADD} exoshell-pypi-ro",
            ],
        )
        self.assertEqual(
            self.built.summary(),
            "1 stale profile, 1 missing credential, 1 profile without instance",
        )

    def test_unknown_when_export_fails_and_no_action(self) -> None:
        fake = gateway()
        fake.broken = {"exoshell-github-cli"}
        built = status.build_status(fake, defs())
        states = {p.id: p.state for p in built.profiles}
        self.assertEqual(states["exoshell-github-cli"], status.UNKNOWN)
        self.assertNotIn(status.CMD_SYNC, [a.command for a in built.next])

    def test_clean_state_has_nothing_to_do(self) -> None:
        fake = FakeGateway(
            {"exoshell-pypi-ro": FREE}, [Instance("r", "exoshell-pypi-ro", [])]
        )
        built = status.build_status(fake, defs())
        self.assertEqual((built.next, built.summary()), ([], ""))
        self.assertIn("Nothing to do.", status.render(built))

    def test_render_table(self) -> None:
        text = status.render(status.build_status(gateway(), defs()))
        lines = text.splitlines()
        self.assertTrue(lines[0].startswith("PROFILE"))
        self.assertIn("exoshell-github-cli", text)
        self.assertIn("2 more profiles available: exoshell providers --all", text)
        self.assertIn("Next:", text)
        self.assertIn(f"{status.CMD_SYNC}", text)
        # A second instance leaves the profile columns blank.
        mail_2 = next(line for line in lines if "mail-2" in line)
        self.assertTrue(mail_2.startswith(" "))

    def test_render_empty(self) -> None:
        self.assertEqual(
            status.render(status.Status([], 0, [])),
            "PROFILE  STATE  INSTANCE  CREDENTIALS\nNo providers to show.",
        )

    def test_hidden_count_singular(self) -> None:
        text = status.render(status.Status([], 1, []))
        self.assertIn("1 more profile available", text)


class CommandTests(unittest.TestCase):
    def run_command(self, *argv: str, fake=None, definitions_=None):
        out, err = io.StringIO(), io.StringIO()
        with (
            mock.patch.object(
                providers_status, "Gateway", return_value=fake or gateway()
            ),
            mock.patch.object(
                providers_status.definitions,
                "load_profiles",
                return_value=definitions_ or defs(),
            ),
            redirect_stdout(out),
            redirect_stderr(err),
        ):
            code = providers_status.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_prints_table_without_prompting(self) -> None:
        with mock.patch("builtins.input", side_effect=AssertionError("prompted")):
            code, out, _ = self.run_command()
        self.assertEqual(code, 0)
        self.assertIn("exoshell-gws-cli", out)

    def test_json_round_trips(self) -> None:
        code, out, _ = self.run_command("--json")
        payload = json.loads(out)
        self.assertEqual((code, payload["version"]), (0, 1))
        self.assertEqual(payload["hidden"], 2)
        self.assertEqual(payload["next"][0]["kind"], "stale")

    def test_check_exit_status(self) -> None:
        self.assertEqual(self.run_command("--check")[0], 1)
        clean = FakeGateway(
            {"exoshell-pypi-ro": FREE}, [Instance("r", "exoshell-pypi-ro", [])]
        )
        self.assertEqual(self.run_command("--check", fake=clean)[0], 0)

    def test_all_shows_everything_without_hint(self) -> None:
        _, out, _ = self.run_command("--all")
        self.assertIn("exoshell-unused", out)
        self.assertNotIn("more profile", out)

    def test_unknown_word_lists_subcommands(self) -> None:
        code, out, err = self.run_command("stauts")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("'stauts' is not a subcommand", err)
        self.assertIn("setup", err)

    def test_known_selection(self) -> None:
        code, out, _ = self.run_command("mail")
        self.assertEqual(code, 0)
        self.assertIn("mail-2", out)

    def test_errors_are_reported(self) -> None:
        for error, text in (
            (OpenShellMissing("x"), "not found"),
            (GatewayError("boom"), "boom"),
        ):
            fake = mock.Mock()
            fake.imported_profile_ids.side_effect = error
            code, _, err = self.run_command(fake=fake)
            self.assertEqual(code, 1)
            self.assertIn(text, err)

    def test_missing_profile_directory_is_an_error(self) -> None:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = providers_status.main(["--profile-dir", "/nonexistent/x"])
        self.assertEqual(code, 1)
        self.assertIn("profile directory not found", err.getvalue())

    def test_help_lists_subcommands(self) -> None:
        self.assertIn("setup", providers_status.build_parser().epilog)
        self.assertNotIn("status", providers_status.build_parser().epilog)


class DoctorAndCompletionTests(unittest.TestCase):
    def test_doctor_warns_with_the_summary(self) -> None:
        with (
            mock.patch("exoshell.providers.gateway.Gateway", return_value=gateway()),
            mock.patch(
                "exoshell.providers.definitions.load_profiles", return_value=defs()
            ),
        ):
            check = doctor.check_providers()
        self.assertEqual(check.status, doctor.WARN)
        self.assertIn("1 stale profile", check.detail)
        self.assertIn("exoshell providers", check.hint)

    def test_doctor_ok_and_unavailable(self) -> None:
        clean = FakeGateway(
            {"exoshell-pypi-ro": FREE}, [Instance("r", "exoshell-pypi-ro", [])]
        )
        with (
            mock.patch("exoshell.providers.gateway.Gateway", return_value=clean),
            mock.patch(
                "exoshell.providers.definitions.load_profiles", return_value=defs()
            ),
        ):
            self.assertEqual(doctor.check_providers().status, doctor.OK)
        with (
            mock.patch(
                "exoshell.providers.gateway.Gateway",
                side_effect=OpenShellMissing("no"),
            ),
            mock.patch(
                "exoshell.providers.definitions.load_profiles", return_value=defs()
            ),
        ):
            check = doctor.check_providers()
        # Gateway() construction does not raise; the call inside does.
        self.assertEqual(check.status, doctor.WARN)

    def test_completion_offers_subcommands_and_profile_ids(self) -> None:
        with mock.patch.object(
            completion, "profile_ids", return_value=["exoshell-github-cli"]
        ):
            got = completion.candidates(["providers", ""])
            self.assertIn("setup", got)
            self.assertIn("rotate", got)
            self.assertIn("exoshell-github-cli", got)
            self.assertEqual(
                completion.candidates(["providers", "exoshell-g"]),
                ["exoshell-github-cli"],
            )
            self.assertIn("--all", completion.candidates(["providers", "--a"]))


if __name__ == "__main__":
    unittest.main()
