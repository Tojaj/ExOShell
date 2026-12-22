# ruff: noqa: S106, S103
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import socket
import stat
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

from exoshell.providers import oauth

AUTH_SERVER = "https://auth.example.com"
META_URL = oauth.RESOURCE_METADATA_URL
AS_META_URL = f"{AUTH_SERVER}/.well-known/oauth-authorization-server"
AS_META = {
    "authorization_endpoint": f"{AUTH_SERVER}/authorize",
    "token_endpoint": f"{AUTH_SERVER}/token",
    "registration_endpoint": f"{AUTH_SERVER}/register",
}


class FakeHttp:
    """Scripted JSON replies keyed by (method, url); records every request."""

    def __init__(self, replies: dict | None = None) -> None:
        self.replies: dict = {
            ("GET", META_URL): (200, {"authorization_servers": [AUTH_SERVER + "/"]}),
            ("GET", AS_META_URL): (200, AS_META),
            ("POST", AS_META["registration_endpoint"]): (
                200,
                {"client_id": "client-1"},
            ),
            ("POST", AS_META["token_endpoint"]): (
                200,
                {"access_token": "access-1", "refresh_token": "refresh-1"},
            ),
        }
        self.replies.update(replies or {})
        self.requests: list[tuple[str, str, dict | None]] = []

    def request(self, method, url, *, form=None, body=None):
        self.requests.append((method, url, dict(form or body or {}) or None))
        reply = self.replies[(method, url)]
        if isinstance(reply, list):
            reply = reply.pop(0)
        return reply

    def posts(self, url: str) -> list[dict]:
        return [r[2] for r in self.requests if r[0] == "POST" and r[1] == url]


def get(url: str) -> int:
    try:
        with urllib.request.urlopen(url, timeout=5) as reply:  # noqa: S310
            return reply.status
    except urllib.error.HTTPError as error:
        return error.code


class TemporaryStore(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.notes: list[str] = []
        self.path = self.root / "state" / "oauth" / "atlassian-mcp.json"
        self.legacy = self.root / "config" / "openshell" / "atlassian-mcp-oauth.json"
        self.store = oauth.StateStore(self.path, self.legacy, self.notes.append)

    def mode(self, path: Path) -> int:
        return stat.S_IMODE(os.lstat(path).st_mode)


class StateStoreTests(TemporaryStore):
    def test_files_are_owner_only_even_with_a_permissive_umask(self) -> None:
        previous = os.umask(0)
        self.addCleanup(os.umask, previous)
        self.store.update("one", client_id="c", refresh_token="r")
        self.assertEqual(self.mode(self.path), 0o600)
        self.assertEqual(self.mode(self.path.parent), 0o700)
        self.assertEqual(
            json.loads(self.path.read_text()),
            {"providers": {"one": {"client_id": "c", "refresh_token": "r"}}},
        )

    def test_the_file_is_never_wider_than_0600_while_it_is_written(self) -> None:
        modes: list[int] = []
        real_replace = os.replace

        def spy(source, target):
            modes.append(self.mode(Path(source)))
            real_replace(source, target)

        os.umask(0)
        self.addCleanup(os.umask, 0o022)
        with mock.patch("os.replace", side_effect=spy):
            self.store.update("one", refresh_token="r")
            self.store.update("one", last_refresh="now")
        self.assertEqual(modes, [0o600, 0o600])
        self.assertEqual(
            [p.name for p in self.path.parent.iterdir()], ["atlassian-mcp.json"]
        )

    def test_update_get_and_clear(self) -> None:
        self.assertEqual(self.store.get("one"), {})
        self.store.update("one", a="1")
        self.store.update("one", b="2")
        self.store.update("two", a="3")
        self.assertEqual(self.store.get("one"), {"a": "1", "b": "2"})
        self.store.clear("one")
        self.assertEqual(self.store.get("one"), {})
        self.assertTrue(self.path.exists())
        self.store.clear("two")
        self.assertFalse(self.path.exists())  # the last entry removes the file
        self.store.clear("two")  # clearing nothing is fine

    def test_wider_permissions_are_tightened_with_a_warning(self) -> None:
        self.store.update("one", a="1")
        os.chmod(self.path, 0o644)
        os.chmod(self.path.parent, 0o755)
        self.assertEqual(self.store.get("one"), {"a": "1"})
        self.assertEqual(
            (self.mode(self.path), self.mode(self.path.parent)), (0o600, 0o700)
        )
        self.assertEqual(len(self.notes), 2)
        self.assertTrue(all("tightened" in note for note in self.notes))

    def test_files_of_other_users_and_links_are_refused(self) -> None:
        self.store.update("one", a="1")
        with (
            mock.patch("os.getuid", return_value=os.getuid() + 1),
            self.assertRaisesRegex(oauth.OAuthError, "not owned by you"),
        ):
            self.store.get("one")
        target = self.path.with_name("elsewhere.json")
        target.write_text('{"providers": {}}')
        self.path.unlink()
        self.path.symlink_to(target)
        with self.assertRaisesRegex(oauth.OAuthError, "symbolic link"):
            self.store.get("one")

    def test_unreadable_or_unexpected_contents_are_errors(self) -> None:
        self.store.update("one", a="1")
        for text in ("not json", "[]", '{"providers": []}'):
            self.path.write_text(text)
            os.chmod(self.path, 0o600)
            with self.subTest(text=text), self.assertRaises(oauth.OAuthError):
                self.store.get("one")

    def test_keyed_legacy_state_moves_to_the_new_place(self) -> None:
        self.legacy.parent.mkdir(parents=True)
        self.legacy.write_text(
            json.dumps(
                {"providers": {"exoshell-atlassian-mcp": {"refresh_token": "r"}}}
            )
        )
        os.chmod(self.legacy, 0o644)
        self.assertEqual(
            self.store.get("exoshell-atlassian-mcp"), {"refresh_token": "r"}
        )
        self.assertFalse(self.legacy.exists())
        self.assertEqual(self.mode(self.path), 0o600)
        self.assertEqual(self.mode(self.path.parent), 0o700)
        self.assertEqual(len([n for n in self.notes if n.startswith("note: moved")]), 1)

    def test_unkeyed_legacy_state_belongs_to_the_old_default_instance(self) -> None:
        self.legacy.parent.mkdir(parents=True)
        self.legacy.write_text(json.dumps({"client_id": "c", "refresh_token": "r"}))
        self.assertEqual(
            self.store.get(oauth.LEGACY_PROVIDER),
            {"client_id": "c", "refresh_token": "r"},
        )
        self.assertFalse(self.legacy.exists())
        self.assertEqual(self.mode(self.path), 0o600)

    def test_bad_legacy_state_is_left_alone(self) -> None:
        self.legacy.parent.mkdir(parents=True)
        for text in ("not json", "[]"):
            self.legacy.write_text(text)
            with self.subTest(text=text):
                self.assertEqual(self.store.get("x"), {})
                self.assertTrue(self.legacy.exists())
                self.assertFalse(self.path.exists())
        self.assertEqual(len(self.notes), 2)

    def test_existing_new_state_wins_over_legacy(self) -> None:
        self.store.update("one", a="new")
        self.legacy.parent.mkdir(parents=True)
        self.legacy.write_text(json.dumps({"providers": {"one": {"a": "old"}}}))
        self.assertEqual(self.store.get("one"), {"a": "new"})
        self.assertTrue(self.legacy.exists())

    def test_default_paths_follow_the_xdg_variables(self) -> None:
        with mock.patch.dict(
            os.environ,
            {
                "XDG_STATE_HOME": str(self.root / "s"),
                "XDG_CONFIG_HOME": str(self.root / "c"),
            },
        ):
            store = oauth.StateStore()
        self.assertEqual(store.path, self.root / "s/exoshell/oauth/atlassian-mcp.json")
        self.assertEqual(
            store.legacy, self.root / "c/openshell/atlassian-mcp-oauth.json"
        )


class PkceTests(unittest.TestCase):
    def test_challenge_is_the_unpadded_sha256_of_the_verifier(self) -> None:
        verifier, challenge = oauth.pkce_pair()
        digest = hashlib.sha256(verifier.encode()).digest()
        self.assertEqual(
            challenge, base64.urlsafe_b64encode(digest).rstrip(b"=").decode()
        )
        self.assertNotIn("=", verifier + challenge)
        self.assertGreaterEqual(len(verifier), 43)
        self.assertNotEqual(verifier, oauth.pkce_pair()[0])


class ClientTestCase(TemporaryStore):
    """Client, browser and redirect helpers; holds no tests of its own."""

    def client(self, http=None, browser=None, **options) -> oauth.OAuthClient:
        self.http = http or FakeHttp()
        self.said: list[str] = []
        return oauth.OAuthClient(
            self.store,
            self.http,
            port=options.pop("port", 0),
            open_browser=browser or (lambda url: None),
            say=self.said.append,
            **options,
        )

    @staticmethod
    def redirect(url: str, **override: str) -> str:
        query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
        base = query["redirect_uri"]
        params = {"code": "code-1", "state": query["state"], **override}
        params = {k: v for k, v in params.items() if v is not None}
        return f"{base}?{urllib.parse.urlencode(params)}"

    def browse(self, *requests: str):
        """A browser stand-in that visits redirect variants in a thread."""

        def open_browser(url: str) -> None:
            self.statuses: list[int] = []
            self.url = url

            def visit() -> None:
                for variant in requests:
                    if variant == "good":
                        target = self.redirect(url)
                    elif variant == "wrong-state":
                        target = self.redirect(url, state="forged")
                    elif variant == "no-state":
                        target = self.redirect(url, state=None)
                    elif variant == "no-code":
                        target = self.redirect(url, code=None)
                    elif variant == "denied":
                        target = self.redirect(url, code=None, error="access_denied")
                    elif variant == "other-path":
                        target = self.redirect(url).replace("/callback", "/other")
                    else:
                        raise AssertionError(variant)
                    self.statuses.append(get(target))

            thread = threading.Thread(target=visit)
            thread.start()
            self.addCleanup(thread.join, 5)

        return open_browser


class ClientTests(ClientTestCase):
    def test_authorize_runs_the_flow_and_stores_only_what_it_must(self) -> None:
        client = self.client(
            browser=self.browse(
                "other-path", "wrong-state", "no-state", "no-code", "good"
            )
        )
        self.assertEqual(client.authorize("inst"), "access-1")
        # Only the genuine redirect is accepted; the others are turned away.
        self.assertEqual(self.statuses, [404, 400, 400, 400, 200])
        query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.url).query))
        self.assertEqual(query["response_type"], "code")
        self.assertEqual(query["code_challenge_method"], "S256")
        self.assertEqual(query["client_id"], "client-1")
        self.assertEqual(query["resource"], oauth.MCP_RESOURCE)
        self.assertTrue(query["redirect_uri"].startswith("http://127.0.0.1:"))
        (registration,) = self.http.posts(AS_META["registration_endpoint"])
        self.assertEqual(registration["redirect_uris"], [query["redirect_uri"]])
        (exchange,) = self.http.posts(AS_META["token_endpoint"])
        self.assertEqual(exchange["code"], "code-1")
        self.assertEqual(exchange["redirect_uri"], query["redirect_uri"])
        self.assertEqual(exchange["resource"], oauth.MCP_RESOURCE)
        digest = hashlib.sha256(exchange["code_verifier"].encode()).digest()
        self.assertEqual(
            query["code_challenge"],
            base64.urlsafe_b64encode(digest).rstrip(b"=").decode(),
        )
        saved = self.store.get("inst")
        self.assertEqual(saved["client_id"], "client-1")
        self.assertEqual(saved["refresh_token"], "refresh-1")
        self.assertIn("last_auth", saved)
        self.assertEqual(self.mode(self.path), 0o600)
        self.assertTrue(
            any(query["state"] in line for line in self.said)
        )  # URL printed
        self.assertNotIn("access-1", " ".join(self.said))

    def test_a_forged_state_alone_never_yields_a_token(self) -> None:
        client = self.client(browser=self.browse("wrong-state"), timeout=0.5)
        with self.assertRaisesRegex(oauth.OAuthError, "timed out"):
            client.authorize("inst")
        self.assertEqual(self.statuses, [400])
        self.assertEqual(self.http.posts(AS_META["token_endpoint"]), [])
        self.assertEqual(self.store.get("inst").get("refresh_token"), None)

    def test_authorization_errors_are_reported(self) -> None:
        client = self.client(browser=self.browse("denied"))
        with self.assertRaisesRegex(
            oauth.OAuthError, "authorization failed: access_denied"
        ):
            client.authorize("inst")

    def test_failed_token_exchange_does_not_echo_the_reply(self) -> None:
        http = FakeHttp(
            {
                ("POST", AS_META["token_endpoint"]): (
                    400,
                    {"error": "invalid_request", "detail": "secret-detail"},
                )
            }
        )
        client = self.client(http, browser=self.browse("good"))
        with self.assertRaises(oauth.OAuthError) as caught:
            client.authorize("inst")
        self.assertIn("invalid_request", str(caught.exception))
        self.assertNotIn("secret-detail", str(caught.exception))

    def test_a_busy_port_is_explained(self) -> None:
        with socket.socket() as blocker:
            blocker.bind(("127.0.0.1", 0))
            blocker.listen(1)
            client = self.client(port=blocker.getsockname()[1])
            with self.assertRaisesRegex(oauth.OAuthError, "ATLASSIAN_OAUTH_PORT"):
                client.authorize("inst")

    def test_a_registered_client_is_reused_for_the_same_redirect(self) -> None:
        self.store.update(
            "inst", client_id="old", redirect_uri="http://127.0.0.1:8793/callback"
        )
        client = self.client(port=8793, browser=self.browse("good"))
        client.authorize("inst")
        self.assertEqual(self.http.posts(AS_META["registration_endpoint"]), [])
        self.assertEqual(self.store.get("inst")["client_id"], "old")

    def test_a_different_redirect_registers_again(self) -> None:
        self.store.update(
            "inst", client_id="old", redirect_uri="http://127.0.0.1:1/callback"
        )
        client = self.client(browser=self.browse("good"))
        client.authorize("inst")
        self.assertEqual(self.store.get("inst")["client_id"], "client-1")

    def test_registration_failure(self) -> None:
        http = FakeHttp(
            {("POST", AS_META["registration_endpoint"]): (400, {"error": "bad"})}
        )
        with self.assertRaisesRegex(oauth.OAuthError, "registration failed: bad"):
            self.client(http).authorize("inst")

    def test_discovery_failures(self) -> None:
        for replies in (
            {("GET", META_URL): (200, {})},
            {("GET", AS_META_URL): (200, {"token_endpoint": "x"})},
        ):
            with self.subTest(replies=replies), self.assertRaises(oauth.OAuthError):
                self.client(FakeHttp(replies)).discover()
        endpoints = self.client().discover()
        self.assertEqual(endpoints.revocation, AS_META["token_endpoint"])  # fallback
        meta = {**AS_META, "revocation_endpoint": f"{AUTH_SERVER}/revoke"}
        self.assertEqual(
            self.client(FakeHttp({("GET", AS_META_URL): (200, meta)}))
            .discover()
            .revocation,
            f"{AUTH_SERVER}/revoke",
        )
        default = self.client(
            FakeHttp(
                {
                    ("GET", AS_META_URL): (
                        200,
                        {
                            k: v
                            for k, v in AS_META.items()
                            if k != "registration_endpoint"
                        },
                    )
                }
            )
        ).discover()
        self.assertEqual(default.registration, f"{oauth.MCP_BASE}/v1/register")


class RefreshRevokeTests(ClientTestCase):
    def stored(self) -> None:
        self.store.update("inst", client_id="c", refresh_token="old-refresh")

    def test_refresh_rotates_the_refresh_token(self) -> None:
        self.stored()
        http = FakeHttp(
            {
                ("POST", AS_META["token_endpoint"]): (
                    200,
                    {"access_token": "access-2", "refresh_token": "new-refresh"},
                )
            }
        )
        client = self.client(http)
        self.assertEqual(client.refresh("inst"), "access-2")
        (request,) = http.posts(AS_META["token_endpoint"])
        self.assertEqual(request["grant_type"], "refresh_token")
        self.assertEqual(request["refresh_token"], "old-refresh")
        saved = self.store.get("inst")
        self.assertEqual(saved["refresh_token"], "new-refresh")
        self.assertIn("last_refresh", saved)

    def test_refresh_without_a_new_refresh_token_keeps_the_old_one(self) -> None:
        self.stored()
        http = FakeHttp(
            {("POST", AS_META["token_endpoint"]): (200, {"access_token": "a"})}
        )
        self.client(http).refresh("inst")
        self.assertEqual(self.store.get("inst")["refresh_token"], "old-refresh")

    def test_refresh_failures(self) -> None:
        client = self.client()
        with self.assertRaises(oauth.ReauthRequired):
            client.refresh("nobody")
        self.stored()
        rejected = FakeHttp(
            {("POST", AS_META["token_endpoint"]): (400, {"error": "invalid_grant"})}
        )
        with self.assertRaises(oauth.ReauthRequired):
            self.client(rejected).refresh("inst")
        broken = FakeHttp(
            {("POST", AS_META["token_endpoint"]): (500, {"error": "server_error"})}
        )
        with self.assertRaisesRegex(oauth.OAuthError, "server_error") as caught:
            self.client(broken).refresh("inst")
        self.assertNotIsInstance(caught.exception, oauth.ReauthRequired)

    def test_has_refresh_state(self) -> None:
        client = self.client()
        self.assertFalse(client.has_refresh_state("inst"))
        self.store.update("inst", client_id="c")
        self.assertFalse(client.has_refresh_state("inst"))
        self.stored()
        self.assertTrue(client.has_refresh_state("inst"))

    def test_revoke_posts_the_refresh_token_and_forget_clears_state(self) -> None:
        self.stored()
        http = FakeHttp({("POST", AS_META["token_endpoint"]): (200, {})})
        client = self.client(http)
        self.assertTrue(client.revoke("inst"))
        (request,) = http.posts(AS_META["token_endpoint"])
        self.assertEqual(request["token"], "old-refresh")
        self.assertEqual(request["token_type_hint"], "refresh_token")
        client.forget("inst")
        self.assertEqual(self.store.get("inst"), {})
        self.assertFalse(client.revoke("inst"))  # nothing left to revoke

    def test_revoke_failure_keeps_the_state(self) -> None:
        self.stored()
        http = FakeHttp(
            {("POST", AS_META["token_endpoint"]): (503, {"error": "unavailable"})}
        )
        with self.assertRaisesRegex(oauth.OAuthError, "HTTP 503"):
            self.client(http).revoke("inst")
        self.assertEqual(self.store.get("inst")["refresh_token"], "old-refresh")

    def test_health_reports_token_age(self) -> None:
        now = datetime(2026, 12, 21, 12, 0, tzinfo=UTC)
        client = self.client(clock=now.timestamp)
        self.assertEqual(
            client.health("inst"), oauth.TokenHealth("none", "no OAuth state")
        )
        self.store.update(
            "inst", refresh_token="r", last_auth=(now - timedelta(days=2)).isoformat()
        )
        self.assertEqual(
            client.health("inst"), oauth.TokenHealth("expired", "authorized 2d ago")
        )
        self.store.update(
            "inst", last_refresh=(now - timedelta(minutes=12)).isoformat()
        )
        self.assertEqual(
            client.health("inst"), oauth.TokenHealth("ok", "refreshed 12m ago")
        )
        self.store.update("inst", last_refresh=(now - timedelta(hours=2)).isoformat())
        self.assertEqual(
            client.health("inst"), oauth.TokenHealth("expired", "refreshed 2h ago")
        )
        self.store.update("inst", last_refresh=now.isoformat())
        self.assertEqual(client.health("inst").detail, "refreshed just now")
        self.store.update("inst", last_refresh="garbage", last_auth="garbage")
        self.assertEqual(
            client.health("inst"), oauth.TokenHealth("expired", "never refreshed")
        )


class UrllibHttpTests(unittest.TestCase):
    def reply(self, status: int, body: bytes) -> mock.MagicMock:
        response = mock.MagicMock()
        response.__enter__.return_value = response
        response.status = status
        response.read.return_value = body
        return response

    def test_requests_and_replies(self) -> None:
        http = oauth.UrllibHttp()
        with mock.patch.object(
            urllib.request, "urlopen", return_value=self.reply(200, b'{"a": 1}')
        ) as opened:
            self.assertEqual(
                http.request("POST", "https://x.example/t", form={"k": "v"}),
                (200, {"a": 1}),
            )
            self.assertEqual(
                http.request("POST", "https://x.example/r", body={"k": "v"}),
                (200, {"a": 1}),
            )
        form_request, json_request = (c.args[0] for c in opened.call_args_list)
        self.assertEqual(form_request.data, b"k=v")
        self.assertEqual(
            form_request.get_header("Content-type"), "application/x-www-form-urlencoded"
        )
        self.assertEqual(json.loads(json_request.data), {"k": "v"})
        self.assertEqual(json_request.get_header("Content-type"), "application/json")

    def test_odd_replies(self) -> None:
        http = oauth.UrllibHttp()
        with mock.patch.object(
            urllib.request, "urlopen", return_value=self.reply(200, b"  ")
        ):
            self.assertEqual(http.request("GET", "https://x.example/"), (200, {}))
        with mock.patch.object(
            urllib.request, "urlopen", return_value=self.reply(200, b"[1]")
        ):
            self.assertEqual(http.request("GET", "https://x.example/"), (200, {}))
        with (
            mock.patch.object(
                urllib.request, "urlopen", return_value=self.reply(200, b"<html>")
            ),
            self.assertRaisesRegex(oauth.OAuthError, "unexpected reply"),
        ):
            http.request("GET", "https://x.example/")

    def test_error_statuses_return_the_json_body(self) -> None:
        error = urllib.error.HTTPError(
            "https://x.example/",
            400,
            "bad",
            {},
            io.BytesIO(b'{"error": "invalid_grant"}'),
        )
        with mock.patch.object(urllib.request, "urlopen", side_effect=error):
            self.assertEqual(
                oauth.UrllibHttp().request("POST", "https://x.example/", form={}),
                (400, {"error": "invalid_grant"}),
            )

    def test_network_failures_and_plain_http_are_errors(self) -> None:
        http = oauth.UrllibHttp()
        with (
            mock.patch.object(
                urllib.request, "urlopen", side_effect=urllib.error.URLError("down")
            ),
            self.assertRaisesRegex(oauth.OAuthError, "x.example failed"),
        ):
            http.request("GET", "https://x.example/")
        with self.assertRaisesRegex(oauth.OAuthError, "non-HTTPS"):
            http.request("GET", "http://x.example/")


if __name__ == "__main__":
    unittest.main()
