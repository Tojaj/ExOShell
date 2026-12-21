# Atlassian Rovo MCP

*Run these commands on the gateway host. Blocks marked as sandbox commands run
inside a sandbox.*

`exoshell-atlassian-mcp` supplies a short-lived OAuth 2.1 Bearer token to the Atlassian
Rovo MCP endpoint used by the image-provided Codex, Claude Code, and OpenCode
configurations. The refresh token remains on the host.

## Set up the provider

```bash
exoshell providers add exoshell-atlassian-mcp
```

This lints and imports the profile if needed, opens a browser for authorization
(the URL is also printed; the redirect comes back to `127.0.0.1:8793`, or the
port in `ATLASSIAN_OAUTH_PORT`), and creates `exoshell-atlassian-mcp` with the
access token. Complete the authorization in the browser within five minutes.
The helper checks the OAuth `state` of the redirect, so only your own request
completes the flow.

The client ID and refresh token stay on the host in
`~/.local/state/exoshell/oauth/atlassian-mcp.json` (a `0700` directory and a
`0600` file, readable only by you from the moment they exist). Access tokens
are never stored there. State from the old helper in
`~/.config/openshell/atlassian-mcp-oauth.json` is moved there automatically the
first time it is needed.

Access tokens last about an hour. Refresh them before starting a sandbox:

```bash
exoshell providers sync          # refreshes the token without a browser
exoshell providers sync -y       # the same, never prompts
```

`exoshell providers` shows whether the token is fresh. If the stored
authorization is missing or was rejected, `sync` says so and
`exoshell providers rotate exoshell-atlassian-mcp` authorizes again in the
browser. To revoke access and delete the instance:

```bash
exoshell providers remove exoshell-atlassian-mcp
```

The refresh token is revoked and the local state cleared before the instance is
deleted. If revoking fails, the local state is kept unless you confirm clearing
it.

## Use it in a session

Attach this provider only to Codex, Claude Code, or OpenCode sandboxes.
Synchronize it before starting a new sandbox or agent process because access
tokens expire in about one hour. Restart the agent after changing its
configuration because MCP configuration is loaded only at startup.
After attaching, detaching, or updating a provider on an existing sandbox, wait
for OpenShell to apply the change, then invoke the helper in a fresh OpenShell
exec or SSH session. An already-running shell retains its old credential
environment. A non-empty placeholder does not establish token validity.

Smoke tests in a newly started sandbox:

```bash
# inside the sandbox
# Codex
exoshell-agent "$PWD" -- codex mcp list

# Claude Code
exoshell-agent "$PWD" -- claude mcp list

# OpenCode
exoshell-agent "$PWD" -- opencode mcp list
```

OpenCode v2 serves CLI requests from a per-user background server inside the
sandbox; a first `mcp list` can report no servers while it is still starting,
so query again before concluding a server is missing. With a synchronized
provider attached, confirm that Atlassian is enabled, then make a read-only MCP
request through the selected agent. Repeat without the provider: Codex and
OpenCode should show it disabled; Claude should omit its image-provided entry.
A project-defined Claude entry with the same name is disabled for that project
instead. No Atlassian request should be attempted.

## How it works

Atlassian MCP is disabled in fresh images. The launcher's `exoshell-agent`
startup helper enables it only when `ATLASSIAN_MCP_BEARER_TOKEN` is non-empty
in the agent's environment. OpenShell supplies an opaque credential placeholder
when the provider is attached; the helper does not inspect or persist the token.
Provider instance names are arbitrary: a separately named instance using the
same credential environment key works too. Missing or empty credentials disable
the integration without an Atlassian connection attempt.

The helper controls the built-in `atlassian` entry at each startup, overriding
conflicting enable/disable settings. Other MCP servers and agent settings are
preserved. Codex uses a command-line override, OpenCode merges an inline runtime
override, and Claude updates its private user configuration and per-project
disabled-server list. Claude state lives in `/sandbox/.claude/.claude.json`
through `CLAUDE_CONFIG_DIR`, within the existing writable filesystem policy.
Bare client invocations bypass this startup decision; use the launcher or
`exoshell-agent` for automatic behavior. Client managed policy and explicit
configuration-source restrictions still apply; this is startup configuration,
not a security boundary.

The provider uses a Bearer token instead of request-body rewriting because
Atlassian rotates refresh tokens. See [ADR 17](https://github.com/Tojaj/ExOShell/blob/main/adrs/adr0017-atlassian-mcp-oauth-bearer.md).
