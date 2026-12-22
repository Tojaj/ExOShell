---
status: accepted
date: 2026-12-21
topics:
  - providers
  - credentials
  - atlassian
  - oauth
---

# 69. Run the Atlassian OAuth helper inside `exoshell providers`

> Amended by [ADR-0076](adr0076-drop-pre-release-compatibility.md): the old state file
> is no longer migrated.

## Context

[ADR-0017](adr0017-atlassian-mcp-oauth-bearer.md) chose a short-lived OAuth 2.1
bearer token in an OpenShell provider, kept fresh by a host-side helper. That
helper was `scripts/atlassian-mcp-oauth.sh`: 450 lines of bash needing `curl`,
`jq`, `openssl` and `python3`, not part of the installed package, with its own
`sync`, `status` and `revoke` verbs beside the `exoshell providers` commands
([ADR-0068](adr0068-one-providers-group-with-status-as-default.md)). It also
did not check the OAuth `state` parameter on the redirect, wrote its state file
under the default umask and only restricted it after the move (briefly
world-readable), and kept it in `~/.config/openshell`, a 0755 directory.

## Decision

We will implement the flow in Python with the standard library only, in
`exoshell.providers.oauth`, and expose it through the credential-source
registry for the `exoshell-atlassian-mcp` profile:

- Discovery (RFC 9728), dynamic client registration, authorization code with
  PKCE S256, a loopback redirect listener with a five-minute timeout that
  accepts only a redirect carrying the expected `state`, refresh with token
  rotation, and revocation.
- State lives in `$XDG_STATE_HOME/exoshell/oauth/atlassian-mcp.json`: a 0700
  directory and a 0600 file that is created owner-only (a temporary file from
  `mkstemp`, then an atomic replace), never wider, even briefly. On read, wider
  permissions are tightened with a warning and a file or directory owned by
  someone else is refused. The old file is migrated once, both its keyed and
  unkeyed shapes, and deleted.
- `providers add` and `providers rotate` authorize (refreshing first when a
  refresh token exists); `providers sync` refreshes tokens without a browser;
  `providers remove` revokes and clears the state. Without a terminal the
  commands never open a browser and name the command to run instead.

The bearer-token decision of ADR-0017 stands; only the helper's implementation
and location change.

## Consequences

- No `curl`, `jq` or `openssl` dependency; the helper ships in the package.
- `exoshell providers` shows token freshness and what to run next.
- The refresh token is a credential: `exoshell uninstall` keeps the OAuth state
  with `--yes` unless `--include-providers` is given.
- Revocation uses the authorization server's `revocation_endpoint` when it
  publishes one, else the token endpoint as the old helper did. A failed revoke
  clears the local state only after an explicit confirmation.
- A busy callback port is an error; `ATLASSIAN_OAUTH_PORT` selects another one.
  A registered client is reused only for the redirect URI it was registered with.

## References

- [OAuth client](../src/exoshell/providers/oauth.py)
- [Credential sources](../src/exoshell/providers/credentials.py)
- [ADR-0017: Atlassian OAuth bearer token](adr0017-atlassian-mcp-oauth-bearer.md)
- [Atlassian guide](../docs/integrations/atlassian.md)
