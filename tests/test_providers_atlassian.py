from __future__ import annotations

import io
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from support import ROOT, FakePrompter

from exoshell.commands import providers_remove, providers_sync
from exoshell.providers import credentials, definitions, flows, oauth, status
from exoshell.providers.gateway import GatewayError, Instance
from exoshell.providers.ui import AssumeYesPrompter

PROFILE = {
    "id": "exoshell-atlassian-mcp",
    "description": "Atlassian.",
    "endpoints": [],
    "binaries": [],
    "credentials": [
        {"name": "bearer_token", "env_vars": ["ATLASSIAN_MCP_BEARER_TOKEN"]}
    ],
}
DEFS = {PROFILE["id"]: definitions.Definition(Path("a.yaml"), PROFILE)}
KEY = credentials.AtlassianOAuth.TOKEN_KEY


class FakeSource:
    """A refreshable source with scripted behaviour."""

    refreshable = True
    supports_revoke = True

    def __init__(self, **behaviour) -> None:
        self.behaviour = behaviour
        self.revoked: list[str] = []
        self.forgotten: list[str] = []

    def _maybe_raise(self, key: str) -> None:
        error = self.behaviour.get(key)
        if error:
            raise error

    def refresh(self, name):
        self._maybe_raise("refresh_error")
        return self.behaviour.get("refresh", {KEY: "new-token"})

    def describe(self, name):
        return self.behaviour.get("health")

    def revoke(self, name, ui):
        self._maybe_raise("revoke_error")
        self.revoked.append(name)
        return self.behaviour.get("revoked", True)

    def forget(self, name):
        self.forgotten.append(name)

    def acquire(self, definition, name, ui, env):
        self._maybe_raise("acquire_error")
        return credentials.Acquired({KEY: "oauth-token"})

    def replacement(self, name, slots, ui, env):
        self._maybe_raise("acquire_error")
        return {KEY: "oauth-token"}


class FakeGateway:
    def __init__(self, instances=(), imported=("exoshell-atlassian-mcp",)) -> None:
        self._instances = list(instances)
        self.imported = set(imported)
        self.updates: list = []
        self.created: list = []
        self.deleted: list[str] = []
        self.fail_update = False
        self.fail_delete = False

    def instances(self):
        return self._instances

    def imported_profile_ids(self):
        return set(self.imported)

    def export_profile(self, profile_id):
        return dict(PROFILE)

    def set_credentials(self, name, secrets):
        if self.fail_update:
            raise GatewayError("update failed")
        self.updates.append((name, dict(secrets)))

    def create(self, name, profile_id, secrets, *, from_existing=False):
        self.created.append((name, profile_id, dict(secrets), from_existing))

    def delete(self, name):
        if self.fail_delete:
            raise GatewayError("delete failed")
        self.deleted.append(name)


def instance(name="atl", kind="exoshell-atlassian-mcp", keys=(KEY,)):
    return Instance(name, kind, list(keys))


def with_source(source):
    return mock.patch.object(credentials, "source_for", return_value=source)


class AtlassianSourceTests(unittest.TestCase):
    def source(self, client) -> credentials.AtlassianOAuth:
        return credentials.AtlassianOAuth(lambda say: client)

    def client(self, **options) -> mock.Mock:
        client = mock.Mock(spec=oauth.OAuthClient)
        client.has_refresh_state.return_value = options.get("state", True)
        client.refresh.side_effect = options.get("refresh", ["access"] * 3)
        client.authorize.return_value = "browser-access"
        return client

    def test_acquire_refreshes_when_state_exists(self) -> None:
        source = self.source(self.client())
        acquired = source.acquire(
            DEFS["exoshell-atlassian-mcp"], "atl", FakePrompter([]), {}
        )
        self.assertEqual(acquired.values, {KEY: "access"})

    def test_acquire_authorizes_in_a_browser_when_there_is_no_state(self) -> None:
        client = self.client(state=False)
        acquired = self.source(client).acquire(
            DEFS["exoshell-atlassian-mcp"], "atl", FakePrompter([]), {}
        )
        self.assertEqual(acquired.values, {KEY: "browser-access"})
        client.authorize.assert_called_once_with("atl")

    def test_a_rejected_refresh_token_falls_back_to_the_browser(self) -> None:
        client = self.client(refresh=[oauth.ReauthRequired("rejected")])
        ui = FakePrompter([])
        values = self.source(client).replacement("atl", [], ui, {})
        self.assertEqual(values, {KEY: "browser-access"})
        self.assertTrue(any("rejected" in m for m in ui.messages))

    def test_without_a_terminal_authorization_fails_with_the_fix(self) -> None:
        for client in (
            self.client(state=False),
            self.client(refresh=[oauth.ReauthRequired("rejected")]),
        ):
            with self.assertRaisesRegex(
                credentials.CredentialError, "providers rotate atl"
            ):
                self.source(client).acquire(
                    DEFS["exoshell-atlassian-mcp"], "atl", AssumeYesPrompter(), {}
                )
            client.authorize.assert_not_called()

    def test_oauth_errors_become_credential_errors(self) -> None:
        client = self.client(refresh=[oauth.OAuthError("network down")])
        with self.assertRaisesRegex(credentials.CredentialError, "network down"):
            self.source(client).replacement("atl", [], FakePrompter([]), {})
        client = self.client(state=False)
        client.authorize.side_effect = oauth.OAuthError("timed out")
        with self.assertRaisesRegex(credentials.CredentialError, "timed out"):
            self.source(client).replacement("atl", [], FakePrompter([]), {})

    def test_refresh_without_prompting(self) -> None:
        self.assertEqual(self.source(self.client()).refresh("atl"), {KEY: "access"})
        self.assertIsNone(self.source(self.client(state=False)).refresh("atl"))
        with self.assertRaises(credentials.ReauthNeeded):
            self.source(self.client(refresh=[oauth.ReauthRequired("x")])).refresh("atl")
        with self.assertRaises(credentials.CredentialError):
            self.source(self.client(refresh=[oauth.OAuthError("x")])).refresh("atl")

    def test_revoke_forget_and_describe(self) -> None:
        client = self.client()
        client.revoke.return_value = True
        client.health.return_value = oauth.TokenHealth("ok", "refreshed 1m ago")
        source = self.source(client)
        self.assertTrue(source.revoke("atl", FakePrompter([])))
        source.forget("atl")
        client.forget.assert_called_once_with("atl")
        self.assertEqual(
            source.describe("atl"),
            credentials.CredentialHealth("ok", "refreshed 1m ago"),
        )
        client.revoke.side_effect = oauth.OAuthError("x")
        client.forget.side_effect = oauth.OAuthError("y")
        client.health.side_effect = oauth.OAuthError("z")
        with self.assertRaises(credentials.CredentialError):
            source.revoke("atl", FakePrompter([]))
        with self.assertRaises(credentials.CredentialError):
            source.forget("atl")
        self.assertEqual(source.describe("atl").state, "none")

    def test_default_client_uses_the_configured_port(self) -> None:
        with mock.patch.dict(os.environ, {"ATLASSIAN_OAUTH_PORT": "9123"}):
            self.assertEqual(
                credentials.AtlassianOAuth._default_client(print).port, 9123
            )
        with (
            mock.patch.dict(os.environ, {"ATLASSIAN_OAUTH_PORT": "abc"}),
            self.assertRaises(credentials.CredentialError),
        ):
            credentials.AtlassianOAuth._default_client(print)
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("ATLASSIAN_OAUTH_PORT", None)
            self.assertEqual(
                credentials.AtlassianOAuth._default_client(print).port,
                oauth.DEFAULT_PORT,
            )

    def test_source_selection_is_decided_in_code(self) -> None:
        self.assertIsInstance(
            credentials.source_for("exoshell-atlassian-mcp"), credentials.AtlassianOAuth
        )
        plain = credentials.source_for("exoshell-github-cli")
        self.assertIsInstance(plain, credentials.EnvOrPrompt)
        self.assertEqual(
            (
                plain.refresh("x"),
                plain.revoke("x", FakePrompter([])),
                plain.forget("x"),
            ),
            (None, False, None),
        )
        self.assertIsNone(plain.describe("x"))


class SyncCredentialTests(unittest.TestCase):
    def run_sync(self, source, gateway, **options):
        ui = FakePrompter([])
        with with_source(source):
            result = flows.sync(
                gateway, ui, DEFS, ["exoshell-atlassian-mcp"], **options
            )
        return result, ui

    def test_tokens_are_refreshed_and_stored(self) -> None:
        gateway = FakeGateway([instance()])
        result, ui = self.run_sync(FakeSource(), gateway)
        self.assertEqual(result.refreshed, ["atl"])
        self.assertEqual(gateway.updates, [("atl", {KEY: "new-token"})])
        self.assertTrue(result.ok)
        self.assertIn("credentials: 1 refreshed (atl)", result.summary())
        self.assertNotIn("new-token", " ".join(ui.messages))

    def test_missing_or_rejected_authorization_needs_rotate_not_failure(self) -> None:
        for behaviour in (
            {"refresh": None},
            {"refresh_error": credentials.ReauthNeeded("rejected")},
        ):
            with self.subTest(behaviour=behaviour):
                result, ui = self.run_sync(
                    FakeSource(**behaviour), FakeGateway([instance()])
                )
                self.assertEqual(result.needs_rotate, ["atl"])
                self.assertTrue(result.ok)
                self.assertIn("providers rotate atl", " ".join(ui.messages))
                self.assertIn("1 need rotate (atl)", result.summary())

    def test_refresh_and_store_failures_fail(self) -> None:
        result, _ = self.run_sync(
            FakeSource(refresh_error=credentials.CredentialError("down")),
            FakeGateway([instance()]),
        )
        self.assertEqual((result.token_failed, result.ok), (["atl"], False))
        gateway = FakeGateway([instance()])
        gateway.fail_update = True
        result, _ = self.run_sync(FakeSource(), gateway)
        self.assertEqual(result.token_failed, ["atl"])

    def test_check_reports_without_refreshing(self) -> None:
        for health, pending in (
            (credentials.CredentialHealth("ok", "refreshed 1m ago"), []),
            (credentials.CredentialHealth("expired", "refreshed 2h ago"), ["atl"]),
            (credentials.CredentialHealth("none", "no OAuth state"), ["atl"]),
            (None, []),
        ):
            with self.subTest(health=health):
                gateway = FakeGateway([instance()])
                result, _ = self.run_sync(
                    FakeSource(health=health), gateway, check=True
                )
                self.assertEqual(result.pending, pending)
                self.assertEqual(result.attention, bool(pending))
                self.assertEqual(gateway.updates, [])

    def test_selected_profiles_limit_the_credential_refresh(self) -> None:
        gateway = FakeGateway([instance()])
        result, _ = self.run_sync(FakeSource(), gateway, credential_types={"other"})
        self.assertEqual(result.refreshed, [])
        # Instances of sources that cannot refresh are ignored.
        gateway = FakeGateway([instance("gh", "exoshell-github-cli")])
        ui = FakePrompter([])
        result = flows.sync(gateway, ui, DEFS, ["exoshell-atlassian-mcp"])
        self.assertEqual(result.refreshed, [])


class SyncCommandTests(unittest.TestCase):
    def test_exit_status_follows_credentials(self) -> None:
        for gateway, check, expected in (
            (FakeGateway([instance()]), False, 0),
            (FakeGateway([instance()]), True, 1),  # expired token is something to do
        ):
            out = io.StringIO()
            source = FakeSource(
                health=credentials.CredentialHealth("expired", "refreshed 2h ago")
            )
            with (
                with_source(source),
                mock.patch.object(providers_sync, "Gateway", return_value=gateway),
                mock.patch.object(
                    providers_sync.definitions, "load_profiles", return_value=DEFS
                ),
                mock.patch.object(gateway, "available", create=True, return_value=True),
                mock.patch.object(providers_sync.state, "record"),
                redirect_stdout(out),
                redirect_stderr(io.StringIO()),
            ):
                args = ["--check"] if check else ["--yes"]
                self.assertEqual(providers_sync.main(args), expected)
        failing = FakeGateway([instance()])
        failing.fail_update = True
        with (
            with_source(FakeSource()),
            mock.patch.object(providers_sync, "Gateway", return_value=failing),
            mock.patch.object(
                providers_sync.definitions, "load_profiles", return_value=DEFS
            ),
            mock.patch.object(failing, "available", create=True, return_value=True),
            mock.patch.object(providers_sync.state, "record"),
            redirect_stdout(io.StringIO()),
            redirect_stderr(io.StringIO()),
        ):
            self.assertEqual(providers_sync.main(["--yes"]), 1)


class AddRotateWithOAuthTests(unittest.TestCase):
    def test_add_creates_the_instance_with_the_token_in_the_environment_only(
        self,
    ) -> None:
        gateway = FakeGateway()
        ui = FakePrompter(["", True])
        with with_source(FakeSource()):
            result = flows.add(gateway, ui, DEFS, ["exoshell-atlassian-mcp"], env={})
        self.assertEqual(result.done, ["exoshell-atlassian-mcp"])
        self.assertEqual(
            gateway.created,
            [
                (
                    "exoshell-atlassian-mcp",
                    "exoshell-atlassian-mcp",
                    {KEY: "oauth-token"},
                    False,
                )
            ],
        )
        self.assertNotIn("oauth-token", " ".join(ui.messages + ui.asked))

    def test_add_with_yes_and_no_authorization_fails_the_item(self) -> None:
        source = FakeSource(
            acquire_error=credentials.CredentialError(
                "run `exoshell providers rotate x`"
            )
        )
        with with_source(source):
            result = flows.add(
                FakeGateway(),
                AssumeYesPrompter(),
                DEFS,
                ["exoshell-atlassian-mcp"],
                assume_yes=True,
                env={},
            )
        self.assertEqual(len(result.failed), 1)
        self.assertIn("providers rotate", result.failed[0][1])

    def test_rotate_stores_the_new_token(self) -> None:
        gateway = FakeGateway([instance()])
        with with_source(FakeSource()):
            result = flows.rotate(gateway, FakePrompter([True]), DEFS, ["atl"], env={})
        self.assertEqual(result.done, ["atl"])
        self.assertEqual(gateway.updates, [("atl", {KEY: "oauth-token"})])

    def test_rotate_reports_credential_errors(self) -> None:
        source = FakeSource(acquire_error=credentials.CredentialError("no browser"))
        with with_source(source):
            result = flows.rotate(
                FakeGateway([instance()]), FakePrompter([]), DEFS, ["atl"], env={}
            )
        self.assertEqual(result.failed, [("atl", "no browser")])


class StatusWithOAuthTests(unittest.TestCase):
    def rows(self, health):
        gateway = FakeGateway([instance()])
        with with_source(FakeSource(health=health)):
            return status.build_status(gateway, DEFS)

    def test_token_states_and_next_steps(self) -> None:
        built = self.rows(credentials.CredentialHealth("ok", "refreshed 12m ago"))
        (row,) = built.profiles
        self.assertEqual(row.instances[0].text, "token ok (refreshed 12m ago)")
        self.assertEqual(built.next, [])
        built = self.rows(credentials.CredentialHealth("expired", "refreshed 2h ago"))
        self.assertEqual(
            built.profiles[0].instances[0].text, "token expired (refreshed 2h ago)"
        )
        self.assertEqual(
            [(a.command, a.reason) for a in built.next],
            [(status.CMD_SYNC, "1 token to refresh")],
        )
        self.assertEqual(built.summary(), "1 token to refresh")
        built = self.rows(credentials.CredentialHealth("none", "no OAuth state"))
        self.assertEqual(built.profiles[0].instances[0].text, "no OAuth state")
        self.assertEqual(
            [(a.command, a.reason) for a in built.next],
            [(f"{status.CMD_ROTATE} atl", "no OAuth state")],
        )
        self.assertEqual(built.summary(), "1 missing credential")

    def test_sync_action_combines_stale_profiles_and_tokens(self) -> None:
        stale = {**PROFILE, "description": "Old."}
        gateway = FakeGateway([instance()])
        gateway.export_profile = lambda profile_id: stale
        with with_source(
            FakeSource(health=credentials.CredentialHealth("expired", "x"))
        ):
            built = status.build_status(gateway, DEFS)
        self.assertEqual(
            [a.reason for a in built.next], ["1 stale profile, 1 token to refresh"]
        )


class RemoveFlowTests(unittest.TestCase):
    def remove(self, source, answers, gateway=None, names=("atl",), ui=None):
        gateway = gateway or FakeGateway([instance()])
        ui = ui or FakePrompter(answers)
        with with_source(source):
            return flows.remove(gateway, ui, list(names)), gateway, ui

    def test_revokes_clears_state_and_deletes(self) -> None:
        source = FakeSource()
        result, gateway, _ = self.remove(source, [True])
        self.assertEqual(result.done, ["atl"])
        self.assertEqual((source.revoked, source.forgotten), (["atl"], ["atl"]))
        self.assertEqual(gateway.deleted, ["atl"])

    def test_declining_keeps_everything(self) -> None:
        source = FakeSource()
        result, gateway, _ = self.remove(source, [False])
        self.assertEqual(
            (result.skipped, gateway.deleted, source.revoked),
            ([("atl", "declined")], [], []),
        )

    def test_unknown_names_and_delete_failures_fail(self) -> None:
        result, _, _ = self.remove(FakeSource(), [], names=("nope",))
        self.assertEqual(result.failed, [("nope", "no such provider instance")])
        gateway = FakeGateway([instance()])
        gateway.fail_delete = True
        result, _, _ = self.remove(FakeSource(), [True], gateway=gateway)
        self.assertEqual(result.failed, [("atl", "delete failed")])

    def test_failed_revoke_clears_state_only_after_a_second_confirmation(self) -> None:
        error = credentials.CredentialError("server down")
        source = FakeSource(revoke_error=error)
        _, gateway, ui = self.remove(source, [True, True])
        self.assertEqual((source.forgotten, gateway.deleted), (["atl"], ["atl"]))
        self.assertTrue(any("could not revoke" in m for m in ui.messages))
        source = FakeSource(revoke_error=error)
        _, gateway, ui = self.remove(source, [True, False])
        self.assertEqual((source.forgotten, gateway.deleted), ([], ["atl"]))
        self.assertTrue(
            any("kept the local authorization state" in m for m in ui.messages)
        )

    def test_without_a_terminal_a_failed_revoke_keeps_the_state(self) -> None:
        source = FakeSource(revoke_error=credentials.CredentialError("server down"))
        self.remove(source, [], ui=AssumeYesPrompter())
        self.assertEqual(source.forgotten, [])

    def test_unreadable_state_is_a_warning(self) -> None:
        source = FakeSource(revoke_error=credentials.CredentialError("down"))
        source.forget = mock.Mock(side_effect=credentials.CredentialError("unreadable"))
        result, _, ui = self.remove(source, [True, True])
        self.assertTrue(result.ok)
        self.assertTrue(any("unreadable" in m for m in ui.messages))

    def test_sources_without_revoke_just_delete(self) -> None:
        gateway = FakeGateway([instance("gh", "exoshell-github-cli")])
        with mock.patch.object(
            credentials, "source_for", return_value=credentials.EnvOrPrompt()
        ):
            result = flows.remove(gateway, FakePrompter([True]), ["gh"])
        self.assertEqual(gateway.deleted, ["gh"])
        self.assertTrue(result.ok)


class RemoveCommandTests(unittest.TestCase):
    def run_remove(self, *arguments, gateway=None, available=True):
        gateway = gateway or FakeGateway([instance()])
        gateway.available = lambda: available
        out, err = io.StringIO(), io.StringIO()
        with (
            with_source(FakeSource()),
            mock.patch.object(providers_remove, "Gateway", return_value=gateway),
            redirect_stdout(out),
            redirect_stderr(err),
        ):
            code = providers_remove.main(list(arguments))
        return code, out.getvalue(), err.getvalue()

    def test_yes_removes(self) -> None:
        code, out, _ = self.run_remove("-y", "atl")
        self.assertEqual(code, 0)
        self.assertIn("removed: 1; skipped: 0; failed: 0", out)

    def test_failures_and_environment_problems(self) -> None:
        self.assertEqual(self.run_remove("-y", "nope")[0], 1)
        code, _, err = self.run_remove("-y", "atl", available=False)
        self.assertEqual(code, 1)
        self.assertIn("not found", err)
        gateway = FakeGateway([instance()])
        gateway.instances = mock.Mock(side_effect=GatewayError("boom"))
        self.assertIn("boom", self.run_remove("-y", "atl", gateway=gateway)[2])
        gateway.instances = mock.Mock(side_effect=EOFError())
        self.assertIn("Interrupted", self.run_remove("-y", "atl", gateway=gateway)[2])

    def test_requires_a_terminal_or_yes(self) -> None:
        code, _, err = self.run_remove("atl")
        self.assertEqual(code, 1)
        self.assertIn("pass --yes", err)

    def test_end_to_end_with_a_fake_openshell(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fake = root / "bin/openshell"
            fake.parent.mkdir()
            fake.write_text(
                f"#!{sys.executable}\n"
                "import json, sys\n"
                "a = sys.argv[1:]\n"
                "open('calls.log', 'a').write(json.dumps(a) + '\\n')\n"
                "if a[:2] == ['provider', 'list']:\n"
                "    print(json.dumps({'providers': [{'name': 'mail', 'type': 't',"
                " 'credential_keys': []}], 'next_page_token': ''}))\n"
            )
            fake.chmod(0o755)
            result = subprocess.run(
                [sys.executable, "-m", "exoshell", "providers", "remove", "-y", "mail"],
                cwd=root,
                env={
                    **os.environ,
                    "PATH": f"{fake.parent}:{os.environ['PATH']}",
                    "PYTHONPATH": str(ROOT / "src"),
                    "XDG_STATE_HOME": str(root / "state"),
                },
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            calls = (root / "calls.log").read_text()
            self.assertIn('["provider", "delete", "mail"]', calls)


if __name__ == "__main__":
    unittest.main()
