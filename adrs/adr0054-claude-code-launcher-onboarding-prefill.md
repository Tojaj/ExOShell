---
status: accepted
date: 2026-12-19
topics:
  - launcher
  - agent-state
  - claude-code
---

# 54. Pre-seed Claude Code onboarding and project trust from the launcher

## Context

Claude Code state lives in `CLAUDE_CONFIG_DIR` (`/sandbox/.claude`), which is
discarded with each `--no-keep` sandbox ([ADR-0016](adr0016-multi-agent-launcher-and-ephemeral-state.md),
[ADR-0019](adr0019-sandbox-lifecycle-for-agent-state.md)). Each new sandbox
therefore repeats three first-run pages: the theme picker, the security notes,
and the folder-trust prompt for `/workspace/<project>`. Users who start several
sandboxes a day pay this cost each time.

Options considered:

- **Static seed in the image.** Trust is keyed on the absolute project path,
  so a fixed file cannot cover arbitrary `/workspace/*` projects.
- **Derived image or customization repository.** Works, but each user
  duplicates the logic ([ADR-0027](adr0027-separate-customization-repository.md)).
- **Keep sandboxes with `--keep`.** Preserves state but conflicts with the
  ephemeral default.
- **Launcher-side merge on every start.** `exoshell-agent` already merges
  `$CLAUDE_CONFIG_DIR/.claude.json` for the Atlassian MCP entry on each start.
  The same mechanism can set the other keys without persisting anything.

The launcher covers only sessions started through `exoshell-agent`. A bare
`claude` typed inside the sandbox is not covered.

## Decision

We will have `exoshell-agent` merge three keys into `.claude.json` for Claude
sessions, on every start:

- `hasCompletedOnboarding: true`, which skips the first-run pages.
- `theme: "auto"`, only when no theme is saved, so a user's choice is kept.
- `projects.<selected project path>.hasTrustDialogAccepted: true`, scoped to
  the exact project and never a wildcard.

The merge preserves all other keys and projects, and it writes atomically with
mode `0600`, as the MCP state already does.

## Consequences

### Positive

- Fresh ephemeral sandboxes open straight to the prompt, with no
  per-sandbox setup.
- No new state persists. The entries are rewritten on each start, so
  `--no-keep` semantics hold.

### Negative

- Trust is accepted without a prompt for the launched project. This is
  acceptable only because the sandbox is the trust boundary; trusting
  arbitrary workspace paths would not be.
- Bare `claude` inside the sandbox still shows the pages. Covering it would
  need a managed settings file, which has not been investigated.
- The `"auto"` theme string and the onboarding gate for the security notes
  were checked against the pinned Claude Code 2.1.352 binary only partly. The
  rebuilt container confirms the behavior; a future Claude Code release may
  change these keys. Revisit this ADR when the pin in
  [ADR-0011](adr0011-pin-sandbox-cli-versions.md) moves.

## References

- [`sandboxes/exoshell-base/exoshell-agent`](../sandboxes/exoshell-base/exoshell-agent) — `initialize_claude_onboarding`
- [`tests/test_atlassian_mcp_startup.py`](../tests/test_atlassian_mcp_startup.py) — `ClaudeOnboardingStateTests`
- [`docs/guide/sessions.md`](../docs/guide/sessions.md) — user-facing note
- [ADR-0016](adr0016-multi-agent-launcher-and-ephemeral-state.md) — ephemeral agent state
