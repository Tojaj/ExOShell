---
status: accepted
date: 2026-12-18
topics:
  - providers
  - credentials
  - oauth
---

# 53. Claude Code subscription via setup-token bearer provider

## Context

[ADR-0016](adr0016-multi-agent-launcher-and-ephemeral-state.md) made
Claude Code use an Anthropic API key and declared Claude subscription
OAuth unsupported. Users on a Claude Pro, Max, Ultra, Team, or
Enterprise subscription otherwise pay per token twice: once for the
subscription used on the host, and again for Console API usage inside
ExOShell.

Interactive subscription login (`/login`) stores OAuth credentials —
including a rotating refresh token — in sandbox-readable state under
`CLAUDE_CONFIG_DIR`. That state is discarded with each ephemeral
sandbox, and copies on the host and in a sandbox would race on
refresh rotation. Four options were considered:

**Option A — Setup-token bearer provider.** Anthropic documents
`claude setup-token` for environments where interactive browser login
is unavailable. It prints a long-lived token for Claude Code without
saving it; the operator stores it in a provider instance as
`CLAUDE_CODE_OAUTH_TOKEN`. Claude Code sends it in the `Authorization`
header, so the existing provider pattern (see
[ADR-0017](adr0017-atlassian-mcp-oauth-bearer.md)) substitutes the
real value only for the bound endpoints and binaries. No OAuth state
files or refresh flow are needed in the sandbox, and usage draws from
subscription plan limits. Downsides: the token is long-lived, it
authenticates model requests only (no Remote Control or `claude.ai`
connectors), and it must never be attached beside an `ANTHROPIC_API_KEY`
provider, which Claude Code prefers.

**Option B — Interactive login or mounted host credentials.**
Mounting the host's `.claude` credentials, or logging in afresh inside
each sandbox, places a readable rotating refresh token within reach of
the agent. This violates the placeholders-not-secrets invariant in `ARCHITECTURE.md` and
risks host/sandbox token divergence after rotation.

**Option C — Host proxy or third-party OAuth client.** A host-side
proxy (or a third-party tool's subscription OAuth flow) would hold the
subscription credentials outside Claude Code. The sandbox would see a
proxy credential, but subscription OAuth tokens are issued for Claude
Code itself, and third-party flows write readable client state (for
example OpenCode's `auth.json`, already prohibited for providers).

**Option D — Keep the API-key profile only.** Fully supported, but
bills per token in addition to the subscription, which is the cost
this option exists to avoid.

## Decision

We will add Option A as a parallel provider profile,
`provider-profiles/provider-claude-code-subscription.yaml`, exporting
`CLAUDE_CODE_OAUTH_TOKEN` with `auth_style: bearer` to
`api.anthropic.com` and `platform.claude.com` for the Claude binaries,
mirroring the API-key profile's endpoints and native body
classification. The interactive-login prohibition in ADR-0016 stands;
this ADR narrows only its blanket subscription statement.

## Consequences

**Positive:**

- Subscription holders can run sandboxed Claude Code against their
  plan limits without a Console API key, while the token stays
  provider-backed and unreadable in the sandbox.
- Ephemeral sandboxes work unchanged: no credential files to persist,
  seed, or clean up, and nothing to re-login per session.

**Negative / constraints:**

- The setup token is a long-lived secret in the gateway credential
  store and must be treated like an API key: generated and entered on
  the host only, rotated or revoked via the provider secret rotation
  helper if exposed, and never committed to configuration or images.
- Setup-token auth covers model requests only. Remote Control and
  `claude.ai` connectors remain unavailable in the sandbox; locally
  configured MCP servers are unaffected.
- Attaching this profile beside any provider exporting
  `ANTHROPIC_API_KEY` silently selects the API key in Claude Code, so
  documentation and tests must keep the two profiles mutually
  exclusive per sandbox.
- Anthropic may change setup-token lifetime, terms, or credential
  precedence. Revisit this ADR if a pinned Claude Code release stops
  accepting `CLAUDE_CODE_OAUTH_TOKEN`, or if endpoint requirements
  grow beyond the API-key profile's hosts.

## References

- [ADR-0016](adr0016-multi-agent-launcher-and-ephemeral-state.md) —
  multi-agent launcher and ephemeral state; subscription bullet
  narrowed by this ADR
- [ADR-0017](adr0017-atlassian-mcp-oauth-bearer.md) — bearer-token
  provider precedent
- [`provider-claude-code-subscription.yaml`](../provider-profiles/provider-claude-code-subscription.yaml)
- [`provider-claude-code-cli.yaml`](../provider-profiles/provider-claude-code-cli.yaml) — API-key profile mirrored here
- [Claude Code setup-token](https://code.claude.com/docs/en/authentication) — long-lived token for CI/headless use
- [`ARCHITECTURE.md`](../ARCHITECTURE.md) — invariants
