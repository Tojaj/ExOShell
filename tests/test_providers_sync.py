from __future__ import annotations

import io
import json
import os
import stat
import sys
import tempfile
import textwrap
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

import yaml

from exoshell import state
from exoshell.commands import providers_sync as update
from exoshell.providers import flows, refresh
from exoshell.providers.gateway import GatewayError, LintResult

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
        print(json.dumps([{{"id": i}} for i in state["live"]]))
    elif arguments[:3] == ["provider", "profile", "export"]:
        live = state["live"].get(arguments[3])
        if live is None:
            print("not found", file=sys.stderr)
            code = 1
        else:
            # Same data as stored, deliberately dumped in a different style.
            yaml.dump(live, sys.stdout, default_style='"', sort_keys=True)
    elif arguments[:4] == ["provider", "list", "-o", "json"]:
        print(json.dumps({{"providers": [], "next_page_token": ""}}))
    elif arguments[:3] == ["provider", "profile", "lint"]:
        pass
    elif arguments[:3] == ["provider", "profile", "update"]:
        with open(arguments[-1]) as stream:
            state["live"][arguments[3]] = yaml.safe_load(stream)
        state["updated"].append(arguments[3])
    else:
        code = 99
    with open(state_path, "w") as stream:
        json.dump(state, stream)
    sys.exit(code)
""")

DEFINITION = {
    "id": "exoshell-test",
    "description": "Test profile.",
    "endpoints": [{"host": "api.example.com", "port": 443, "access": "read-only"}],
    "binaries": ["/usr/bin/tool"],
    "credentials": [{"name": "token", "env_vars": ["TOKEN"]}],
}


def live_copy(**changes: object) -> dict:
    live = json.loads(json.dumps(DEFINITION))
    live["resource_version"] = "7"
    live["credentials"][0]["query_param"] = ""  # gateway-added default
    live.update(changes)
    return live


class MergeTests(unittest.TestCase):
    def test_formatting_only_difference_is_not_a_change(self) -> None:
        live = live_copy()
        merged = refresh.merge(live, DEFINITION, "definition")
        self.assertFalse(refresh.differs(live, merged))

    def test_gateway_defaults_in_endpoints_are_ignored(self) -> None:
        live = live_copy()
        live["endpoints"][0]["tls"] = ""
        merged = refresh.merge(live, DEFINITION, "definition")
        self.assertFalse(refresh.differs(live, merged))

    def test_merge_keeps_live_metadata_and_refreshes_fields(self) -> None:
        live = live_copy(description="Old.")
        merged = refresh.merge(live, DEFINITION, "definition")
        self.assertTrue(refresh.differs(live, merged))
        self.assertEqual(merged["resource_version"], "7")
        self.assertEqual(merged["description"], "Test profile.")

    def test_every_definition_field_is_applied(self) -> None:
        definition = dict(
            DEFINITION,
            category="agent",
            credentials=[
                {"name": "token", "env_vars": ["TOKEN"], "auth_style": "bearer"},
                {"name": "extra", "env_vars": ["EXTRA"]},
            ],
            discovery={"credentials": ["token"]},
            annotations={"origin": "definition"},
        )
        live = live_copy(
            source="user",
            scope="workspace",
            category="other",
            annotations={"origin": "live", "mine": "kept"},
            files=[{"path": "/x", "content": "local edit"}],
        )
        merged = refresh.merge(live, definition, "definition")
        self.assertTrue(refresh.differs(live, merged))
        self.assertEqual(merged["category"], "agent")
        self.assertEqual(merged["discovery"], {"credentials": ["token"]})
        self.assertNotIn("files", merged)
        self.assertEqual(
            merged["annotations"], {"origin": "definition", "mine": "kept"}
        )
        self.assertEqual((merged["source"], merged["scope"]), ("user", "workspace"))
        self.assertEqual(
            refresh.credential_changes(live, merged),
            ["new credential extra", "changed credential token"],
        )
        self.assertEqual(
            refresh.credential_changes(merged, live),
            ["removed credential extra", "changed credential token"],
        )

    def test_unset_fields_match_the_defaults_the_gateway_exports(self) -> None:
        live = live_copy(category="other", inference_capable=False)
        live["credentials"][0]["required"] = False
        merged = refresh.merge(live, DEFINITION, "definition")
        self.assertFalse(refresh.differs(live, merged))
        self.assertEqual(refresh.unified_diff(live, merged), "")

    def test_missing_field_in_definition_is_an_error(self) -> None:
        with self.assertRaisesRegex(ValueError, "no 'binaries'"):
            refresh.merge(live_copy(), {"description": "x", "endpoints": []}, "d.yaml")

    def test_widening_reports_new_hosts_binaries_and_access(self) -> None:
        live = live_copy(
            endpoints=[{"host": "api.example.com", "port": 443, "access": "none"}],
            binaries=[],
        )
        definition = dict(
            DEFINITION,
            endpoints=[
                {"host": "api.example.com", "port": 443, "access": "read-only"},
                {"host": "new.example.com", "port": 443},
            ],
        )
        notes = refresh.widening(live, refresh.merge(live, definition, "d"))
        self.assertEqual(
            notes,
            [
                "endpoint api.example.com:443 access 'none' -> 'read-only'",
                "new endpoint new.example.com:443",
                "new binary /usr/bin/tool",
            ],
        )

    def test_diff_has_no_noise_when_only_one_line_changes(self) -> None:
        live = live_copy(description="Old.")
        diff = refresh.unified_diff(live, refresh.merge(live, DEFINITION, "d"))
        changed = [line for line in diff.splitlines() if line[:1] in "+-"]
        self.assertEqual(len(changed), 4)  # two headers, one removed, one added


def SUMMARY(updated, current, skipped, stale, failed) -> str:
    return flows.SyncResult(updated, current, skipped, stale, failed).summary()


class SummaryTests(unittest.TestCase):
    def test_lists_names_only_for_groups_needing_attention(self) -> None:
        self.assertEqual(SUMMARY([], ["a", "b"], [], [], []), "summary: 2 up to date")
        self.assertEqual(
            SUMMARY(["u"], ["a"], ["s"], [], ["f", "g"]),
            "summary: 1 up to date, 1 updated (u), 1 skipped (s), 2 failed (f, g)",
        )
        self.assertEqual(
            SUMMARY([], [], [], ["x"], []),
            "summary: 0 up to date, 1 out of date (x)",
        )


class MainTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        root = Path(self.temp.name)
        (root / "bin").mkdir()
        fake = root / "bin/openshell"
        fake.write_text(FAKE_OPENSHELL)
        fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
        self.profiles = root / "profiles"
        self.profiles.mkdir()
        (self.profiles / "test.yaml").write_text(yaml.safe_dump(DEFINITION))
        self.state_path = root / "state.json"
        self.set_live({"exoshell-test": live_copy()})
        patcher = mock.patch.dict(
            os.environ,
            {
                "PATH": f"{root / 'bin'}:{os.environ['PATH']}",
                "FAKE_STATE": str(self.state_path),
            },
        )
        patcher.start()
        self.addCleanup(patcher.stop)

    def set_live(self, live: dict) -> None:
        self.state_path.write_text(
            json.dumps({"calls": [], "live": live, "updated": []})
        )

    @property
    def state(self) -> dict:
        return json.loads(self.state_path.read_text())

    def run_main(self, *arguments: str, answer: str = "") -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with (
            redirect_stdout(out),
            redirect_stderr(err),
            mock.patch("builtins.input", return_value=answer),
        ):
            status = update.main(["--profile-dir", str(self.profiles), *arguments])
        return status, out.getvalue(), err.getvalue()

    def test_up_to_date_profile_prompts_nothing_and_changes_nothing(self) -> None:
        status, out, _ = self.run_main()
        self.assertEqual(status, 0)
        self.assertIn("up to date: exoshell-test", out)
        self.assertIn("summary: 1 up to date", out)
        self.assertNotIn("---", out)
        self.assertEqual(self.state["updated"], [])
        self.assertIn(state.PROFILES_KEY, state.read())

    def test_selecting_profiles_does_not_record_the_stamp(self) -> None:
        self.run_main("exoshell-test")
        self.assertNotIn(state.PROFILES_KEY, state.read())

    def test_declined_update_does_not_record_the_stamp(self) -> None:
        self.set_live({"exoshell-test": live_copy(description="Old.")})
        self.run_main(answer="n")
        self.assertNotIn(state.PROFILES_KEY, state.read())

    def test_stale_profile_shows_diff_and_applies_when_confirmed(self) -> None:
        self.set_live({"exoshell-test": live_copy(description="Old.")})
        status, out, _ = self.run_main(answer="y")
        self.assertEqual(status, 0)
        self.assertIn("-description: Old.", out)
        self.assertIn("+description: Test profile.", out)
        self.assertEqual(self.state["updated"], ["exoshell-test"])
        self.assertEqual(self.state["live"]["exoshell-test"]["resource_version"], "7")

    def test_declining_skips_the_update(self) -> None:
        self.set_live({"exoshell-test": live_copy(description="Old.")})
        status, out, _ = self.run_main(answer="n")
        self.assertEqual(status, 0)
        self.assertIn("1 skipped (exoshell-test)", out)
        self.assertEqual(self.state["updated"], [])

    def test_yes_applies_without_prompting_and_still_prints_diff(self) -> None:
        self.set_live({"exoshell-test": live_copy(description="Old.")})
        with mock.patch("builtins.input", side_effect=AssertionError("prompted")):
            out = io.StringIO()
            with redirect_stdout(out):
                status = update.main(
                    ["--profile-dir", str(self.profiles), "--assume-yes"]
                )
        self.assertEqual(status, 0)
        self.assertIn("+description: Test profile.", out.getvalue())
        self.assertEqual(self.state["updated"], ["exoshell-test"])

    def test_check_reports_stale_without_changing_anything(self) -> None:
        self.set_live({"exoshell-test": live_copy(description="Old.")})
        status, out, _ = self.run_main("--check")
        self.assertEqual(status, 1)
        self.assertIn("+description: Test profile.", out)
        self.assertEqual(self.state["updated"], [])

    def test_profile_without_definition_is_skipped(self) -> None:
        self.set_live({"custom": live_copy(id="custom")})
        status, out, _ = self.run_main("custom")
        self.assertEqual(status, 0)
        self.assertIn("skip: custom has no definition", out)

    def test_export_failure_is_reported_and_fails(self) -> None:
        self.set_live({})
        status, _, err = self.run_main("exoshell-test")
        self.assertEqual(status, 1)
        self.assertIn("could not export exoshell-test", err)

    def test_missing_openshell_is_reported(self) -> None:
        with mock.patch.dict(os.environ, {"PATH": "/nonexistent"}):
            status, _, err = self.run_main()
        self.assertEqual(status, 1)
        self.assertIn("not found", err)

    def test_check_with_nothing_stale_exits_zero(self) -> None:
        status, out, _ = self.run_main("--check")
        self.assertEqual(status, 0)
        self.assertIn("summary: 1 up to date", out)

    def test_missing_profile_directory_is_an_error(self) -> None:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            status = update.main(["--profile-dir", "/nonexistent/dir"])
        self.assertEqual(status, 1)
        self.assertIn("profile directory not found", err.getvalue())

    def test_lint_failure_and_update_failure_are_failures(self) -> None:
        self.set_live({"exoshell-test": live_copy(description="Old.")})
        gateway = mock.Mock(wraps=update.Gateway())
        gateway.lint.return_value = LintResult(False, "bad")
        with mock.patch.object(update, "Gateway", return_value=gateway):
            status, out, _ = self.run_main("--yes")
        self.assertEqual(status, 1)
        self.assertIn("1 failed (exoshell-test)", out)
        gateway = mock.Mock(wraps=update.Gateway())
        gateway.update_profile.side_effect = GatewayError("update failed", "denied")
        with mock.patch.object(update, "Gateway", return_value=gateway):
            status, out, err = self.run_main("--yes")
        self.assertEqual(status, 1)
        self.assertIn("denied", out)
        self.assertIn("update failed", err)

    def test_no_imported_profiles_is_an_error(self) -> None:
        self.set_live({})
        status, _, err = self.run_main()
        self.assertEqual(status, 1)
        self.assertIn("no imported profiles", err)


if __name__ == "__main__":
    unittest.main()
