"""OAuth 2.1 for Atlassian Rovo MCP: authorization code flow with PKCE (S256).

Standard library only. The client discovers the authorization server from the
MCP resource (RFC 9728), registers itself dynamically, listens on a loopback
port for the redirect, and keeps only the client ID and the refresh token on
the host, in a file that is owner-only from the moment it exists. The access
token (about an hour) is handed to the caller and never stored here.
"""

from __future__ import annotations

import base64
import hashlib
import http.server
import json
import os
import secrets
import stat
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

from exoshell import state as exoshell_state

MCP_BASE = "https://mcp.atlassian.com"
MCP_RESOURCE = f"{MCP_BASE}/v2/mcp"
RESOURCE_METADATA_URL = f"{MCP_BASE}/.well-known/oauth-protected-resource/v2/mcp"
DEFAULT_PORT = 8793
CALLBACK_TIMEOUT = 300.0
# Access tokens live about an hour; treat older ones as expired.
TOKEN_LIFETIME = 55 * 60
STATE_FILE = "atlassian-mcp.json"
# The unkeyed state of the old helper belonged to this instance name.
LEGACY_PROVIDER = "atlassian-mcp"


class OAuthError(Exception):
    """A step of the OAuth exchange failed."""


class ReauthRequired(OAuthError):
    """The stored refresh token was rejected (or is missing): authorize again."""


class Http(Protocol):
    def request(
        self,
        method: str,
        url: str,
        *,
        form: Mapping[str, str] | None = None,
        body: Mapping[str, Any] | None = None,
    ) -> tuple[int, dict[str, Any]]:
        """Send a request; return the status and the JSON object of the reply."""


class UrllibHttp:
    """HTTPS requests with urllib. Error replies are returned, not raised."""

    def request(
        self,
        method: str,
        url: str,
        *,
        form: Mapping[str, str] | None = None,
        body: Mapping[str, Any] | None = None,
    ) -> tuple[int, dict[str, Any]]:
        if not url.startswith("https://"):
            raise OAuthError(f"refusing a non-HTTPS URL: {url}")
        headers = {"Accept": "application/json"}
        data = None
        if form is not None:
            data = urllib.parse.urlencode(form).encode()
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        elif body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(  # noqa: S310 (https enforced above)
            url, data=data, method=method, headers=headers
        )
        try:
            with urllib.request.urlopen(request, timeout=30) as reply:  # noqa: S310
                status, raw = reply.status, reply.read()
        except urllib.error.HTTPError as error:
            status, raw = error.code, error.read()
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            host = urllib.parse.urlsplit(url).netloc
            raise OAuthError(f"request to {host} failed: {error}") from error
        if not raw.strip():
            return status, {}
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as error:
            raise OAuthError(f"unexpected reply (HTTP {status}) from {url}") from error
        return status, parsed if isinstance(parsed, dict) else {}


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def pkce_pair() -> tuple[str, str]:
    """A code verifier and its S256 challenge."""
    verifier = _b64url(secrets.token_bytes(32))
    return verifier, _b64url(hashlib.sha256(verifier.encode("ascii")).digest())


class StateStore:
    """Per-instance OAuth state, owner-only: a 0700 directory and a 0600 file.

    The file never exists with wider permissions: writes go to a temporary file
    created 0600 in the same directory and are moved over the target. On read,
    wider permissions are tightened with a warning, and a file or directory
    owned by someone else is refused. Shape:
    ``{"providers": {name: {client_id, refresh_token, last_auth, last_refresh}}}``.
    """

    def __init__(
        self,
        path: Path | None = None,
        legacy: Path | None = None,
        notify: Callable[[str], None] | None = None,
    ) -> None:
        self.path = path or exoshell_state.state_dir() / "oauth" / STATE_FILE
        if legacy is None:
            config = os.environ.get("XDG_CONFIG_HOME", "")
            base = (
                Path(config) if Path(config).is_absolute() else Path.home() / ".config"
            )
            legacy = base / "openshell" / "atlassian-mcp-oauth.json"
        self.legacy = legacy
        self._notify = notify or (lambda message: None)

    # -- permissions -------------------------------------------------------

    def _check_owner_only(self, target: Path, mode: int, label: str) -> None:
        info = os.lstat(target)
        if stat.S_ISLNK(info.st_mode):
            raise OAuthError(f"{label} {target} is a symbolic link; refusing to use it")
        if info.st_uid != os.getuid():
            raise OAuthError(
                f"{label} {target} is not owned by you; refusing to use it"
            )
        if info.st_mode & 0o077:
            os.chmod(target, mode)
            self._notify(f"warning: tightened permissions of {target} to {mode:04o}")

    def _prepare_directory(self, create: bool) -> bool:
        directory = self.path.parent
        if create:
            directory.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.mkdir(directory, 0o700)
            except FileExistsError:
                pass
        elif not os.path.lexists(directory):
            return False
        self._check_owner_only(directory, 0o700, "state directory")
        return True

    # -- reading -----------------------------------------------------------

    def _load(self) -> dict[str, dict[str, str]]:
        self._migrate()
        if not self._prepare_directory(create=False) or not os.path.lexists(self.path):
            return {}
        self._check_owner_only(self.path, 0o600, "state file")
        try:
            fd = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW)
            with os.fdopen(fd, encoding="utf-8") as stream:
                data = json.load(stream)
        except (OSError, json.JSONDecodeError) as error:
            raise OAuthError(f"cannot read OAuth state {self.path}: {error}") from error
        providers = data.get("providers") if isinstance(data, dict) else None
        if not isinstance(providers, dict):
            raise OAuthError(f"unexpected contents in OAuth state {self.path}")
        return {
            str(name): {k: v for k, v in entry.items() if isinstance(v, str)}
            for name, entry in providers.items()
            if isinstance(entry, dict)
        }

    def get(self, name: str) -> dict[str, str]:
        return dict(self._load().get(name, {}))

    # -- writing -----------------------------------------------------------

    def _save(self, providers: dict[str, dict[str, str]]) -> None:
        if not providers:
            self.path.unlink(missing_ok=True)
            return
        self._prepare_directory(create=True)
        descriptor, temporary = tempfile.mkstemp(
            dir=self.path.parent, prefix=".atlassian-mcp.", suffix=".tmp"
        )
        try:
            os.fchmod(descriptor, 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                json.dump({"providers": providers}, stream, indent=2)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self.path)
        except BaseException:
            Path(temporary).unlink(missing_ok=True)
            raise

    def update(self, name: str, **fields: str) -> None:
        providers = self._load()
        providers.setdefault(name, {}).update(fields)
        self._save(providers)

    def clear(self, name: str) -> None:
        providers = self._load()
        if providers.pop(name, None) is not None:
            self._save(providers)

    # -- migration from the old helper -------------------------------------

    def _migrate(self) -> None:
        if os.path.lexists(self.path) or not self.legacy.is_file():
            return
        try:
            data = json.loads(self.legacy.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            self._notify(f"warning: ignoring unreadable OAuth state {self.legacy}")
            return
        if isinstance(data, dict) and isinstance(data.get("providers"), dict):
            providers = data["providers"]
        elif isinstance(data, dict):
            providers = {LEGACY_PROVIDER: data}  # the unkeyed shape
        else:
            self._notify(f"warning: ignoring unexpected OAuth state {self.legacy}")
            return
        cleaned = {
            str(name): {k: v for k, v in entry.items() if isinstance(v, str)}
            for name, entry in providers.items()
            if isinstance(entry, dict)
        }
        self._save(cleaned)
        self.legacy.unlink()
        self._notify(f"note: moved OAuth state from {self.legacy} to {self.path}")


@dataclass(frozen=True)
class TokenHealth:
    state: str  # "ok", "expired" or "none"
    detail: str = ""


def _age(seconds: float) -> str:
    if seconds < 60:
        return "just now"
    if seconds < 3600:
        return f"{int(seconds // 60)}m ago"
    if seconds < 86400:
        return f"{int(seconds // 3600)}h ago"
    return f"{int(seconds // 86400)}d ago"


@dataclass(frozen=True)
class _Endpoints:
    authorization: str
    token: str
    registration: str
    revocation: str


class _CallbackServer(http.server.HTTPServer):
    """Loopback server that waits for the authorization redirect."""

    allow_reuse_address = True

    def __init__(self, port: int, expected_state: str) -> None:
        super().__init__(("127.0.0.1", port), _Handler)
        self.expected_state = expected_state
        self.outcome: tuple[str, str] | None = None  # ("code" | "error", value)

    @property
    def port(self) -> int:
        return int(self.server_address[1])

    def wait(self, timeout: float) -> tuple[str, str]:
        deadline = time.monotonic() + timeout
        while self.outcome is None:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise OAuthError("timed out waiting for the browser authorization")
            self.timeout = min(remaining, 1.0)
            self.handle_request()
        return self.outcome


class _Handler(http.server.BaseHTTPRequestHandler):
    server: _CallbackServer

    def log_message(self, format: str, *args: object) -> None:
        pass

    def _reply(self, status: int, message: str) -> None:
        body = f"<html><body><h2>{message}</h2></body></html>".encode()
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        parts = urllib.parse.urlsplit(self.path)
        if parts.path != "/callback":
            self._reply(404, "Not found")
            return
        query = urllib.parse.parse_qs(parts.query)
        given = query.get("state", [""])[0]
        if not secrets.compare_digest(
            given.encode(), self.server.expected_state.encode()
        ):
            # Not our redirect: ignore it and keep waiting for the real one.
            self._reply(400, "Invalid state; authorization request ignored.")
            return
        if "error" in query:
            self.server.outcome = ("error", query["error"][0])
            self._reply(400, "Authorization failed. You may close this tab.")
        elif query.get("code", [""])[0]:
            self.server.outcome = ("code", query["code"][0])
            self._reply(200, "Authorization complete. You may close this tab.")
        else:
            self._reply(400, "Missing authorization code.")


def _reason(reply: Mapping[str, Any]) -> str:
    """The error code of a reply, without echoing anything that could be secret."""
    error = reply.get("error")
    return error if isinstance(error, str) and len(error) < 80 else "unexpected reply"


class OAuthClient:
    def __init__(
        self,
        store: StateStore,
        http_client: Http | None = None,
        *,
        port: int = DEFAULT_PORT,
        open_browser: Callable[[str], object] = webbrowser.open,
        say: Callable[[str], None] | None = None,
        timeout: float = CALLBACK_TIMEOUT,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.store = store
        self.http = http_client or UrllibHttp()
        self.port = port
        self.open_browser = open_browser
        self.say = say or (lambda message: None)
        self.timeout = timeout
        self.clock = clock

    # -- discovery and registration ----------------------------------------

    def discover(self) -> _Endpoints:
        _, resource = self.http.request("GET", RESOURCE_METADATA_URL)
        servers = resource.get("authorization_servers")
        if not (servers and isinstance(servers[0], str)):
            raise OAuthError("no authorization server in the resource metadata")
        issuer = servers[0].rstrip("/")
        _, meta = self.http.request(
            "GET", f"{issuer}/.well-known/oauth-authorization-server"
        )
        authorization, token = (
            meta.get("authorization_endpoint"),
            meta.get("token_endpoint"),
        )
        if not (isinstance(authorization, str) and isinstance(token, str)):
            raise OAuthError("authorization server metadata lacks its endpoints")
        registration = meta.get("registration_endpoint")
        revocation = meta.get("revocation_endpoint")
        return _Endpoints(
            authorization,
            token,
            registration
            if isinstance(registration, str)
            else f"{MCP_BASE}/v1/register",
            revocation if isinstance(revocation, str) else token,
        )

    def _client_id(self, name: str, endpoints: _Endpoints, redirect_uri: str) -> str:
        entry = self.store.get(name)
        default = f"http://127.0.0.1:{DEFAULT_PORT}/callback"
        if (
            entry.get("client_id")
            and entry.get("redirect_uri", default) == redirect_uri
        ):
            self.say("reusing the registered OAuth client")
            return entry["client_id"]
        _, reply = self.http.request(
            "POST",
            endpoints.registration,
            body={
                "client_name": "openshell-atlassian-mcp",
                "redirect_uris": [redirect_uri],
                "grant_types": ["authorization_code", "refresh_token"],
                "response_types": ["code"],
                "token_endpoint_auth_method": "none",
            },
        )
        client_id = reply.get("client_id")
        if not isinstance(client_id, str) or not client_id:
            raise OAuthError(f"client registration failed: {_reason(reply)}")
        self.store.update(name, client_id=client_id, redirect_uri=redirect_uri)
        self.say("registered a new OAuth client")
        return client_id

    # -- flows -------------------------------------------------------------

    def has_refresh_state(self, name: str) -> bool:
        entry = self.store.get(name)
        return bool(entry.get("client_id") and entry.get("refresh_token"))

    def authorize(self, name: str) -> str:
        """Run the browser flow; store the refresh token; return the access token."""
        endpoints = self.discover()
        verifier, challenge = pkce_pair()
        state = secrets.token_hex(16)
        try:
            server = _CallbackServer(self.port, state)
        except OSError as error:
            raise OAuthError(
                f"cannot listen on 127.0.0.1:{self.port} ({error}); "
                "set ATLASSIAN_OAUTH_PORT to a free port"
            ) from error
        try:
            redirect_uri = f"http://127.0.0.1:{server.port}/callback"
            client_id = self._client_id(name, endpoints, redirect_uri)
            query = urllib.parse.urlencode(
                {
                    "response_type": "code",
                    "client_id": client_id,
                    "redirect_uri": redirect_uri,
                    "code_challenge": challenge,
                    "code_challenge_method": "S256",
                    "state": state,
                    "resource": MCP_RESOURCE,
                }
            )
            url = f"{endpoints.authorization}?{query}"
            self.say(f"Open this URL in your browser to authorize:\n\n  {url}\n")
            try:
                self.open_browser(url)
            except Exception:  # noqa: BLE001, S110 (the URL is printed anyway)
                pass
            self.say(f"Waiting for the redirect on 127.0.0.1:{server.port} ...")
            kind, value = server.wait(self.timeout)
        finally:
            server.server_close()
        if kind == "error":
            raise OAuthError(f"authorization failed: {value[:80]}")
        _, reply = self.http.request(
            "POST",
            endpoints.token,
            form={
                "grant_type": "authorization_code",
                "client_id": client_id,
                "code": value,
                "redirect_uri": redirect_uri,
                "code_verifier": verifier,
                "resource": MCP_RESOURCE,
            },
        )
        access = reply.get("access_token")
        if not isinstance(access, str) or not access:
            raise OAuthError(f"token request failed: {_reason(reply)}")
        fields = {"last_auth": _now()}
        if isinstance(reply.get("refresh_token"), str):
            fields["refresh_token"] = reply["refresh_token"]
        self.store.update(name, **fields)
        return access

    def refresh(self, name: str) -> str:
        """Exchange the refresh token for a new access token (tokens rotate)."""
        entry = self.store.get(name)
        if not (entry.get("client_id") and entry.get("refresh_token")):
            raise ReauthRequired("no refresh token stored")
        endpoints = self.discover()
        _, reply = self.http.request(
            "POST",
            endpoints.token,
            form={
                "grant_type": "refresh_token",
                "client_id": entry["client_id"],
                "refresh_token": entry["refresh_token"],
                "resource": MCP_RESOURCE,
            },
        )
        access = reply.get("access_token")
        if not isinstance(access, str) or not access:
            if reply.get("error") == "invalid_grant":
                raise ReauthRequired("the stored refresh token was rejected")
            raise OAuthError(f"token refresh failed: {_reason(reply)}")
        fields = {"last_refresh": _now()}
        if isinstance(reply.get("refresh_token"), str):
            fields["refresh_token"] = reply["refresh_token"]  # Atlassian rotates it
        self.store.update(name, **fields)
        return access

    def revoke(self, name: str) -> bool:
        """Revoke the refresh token at the server. False when none is stored."""
        entry = self.store.get(name)
        if not (entry.get("client_id") and entry.get("refresh_token")):
            return False
        endpoints = self.discover()
        status, reply = self.http.request(
            "POST",
            endpoints.revocation,
            form={
                "token": entry["refresh_token"],
                "token_type_hint": "refresh_token",
                "client_id": entry["client_id"],
            },
        )
        if status >= 400:
            raise OAuthError(f"revocation failed (HTTP {status}): {_reason(reply)}")
        return True

    def forget(self, name: str) -> None:
        self.store.clear(name)

    def health(self, name: str) -> TokenHealth:
        entry = self.store.get(name)
        if not entry.get("refresh_token"):
            return TokenHealth("none", "no OAuth state")
        stamps = []
        for key, label in (("last_refresh", "refreshed"), ("last_auth", "authorized")):
            try:
                stamps.append((datetime.fromisoformat(entry[key]).timestamp(), label))
            except (KeyError, ValueError):
                continue
        if not stamps:
            return TokenHealth("expired", "never refreshed")
        when, label = max(stamps)
        age = max(0.0, self.clock() - when)
        state = "ok" if age < TOKEN_LIFETIME else "expired"
        return TokenHealth(state, f"{label} {_age(age)}")
