---
status: accepted
date: 2026-12-21
topics:
  - providers
  - launcher
---

# 68. Provide one `exoshell providers` group with status as the default

## Context

Provider handling was spread over `providers setup`, `providers rotate`,
`providers update` and `scripts/atlassian-mcp-oauth.sh`. Each had its own way to
choose a profile, create or update an instance and handle credentials, and none
showed what was wrong: users had to run each command to find out. Nothing has
been released to PyPI yet, so command names can still change without aliases.
[ADR-0061](adr0061-lazy-modular-command-tree.md) kept the
commands separate "until they are unified".

Options considered: keep the three commands and add a fourth `status`; build a
TUI; or one group whose bare form reports status and whose verbs act on it, on
top of a UI-free core.

## Decision

We will provide one `exoshell providers` group:

- Bare `exoshell providers` (and `providers status`) is a read-only report of
  profiles, instances and credentials, with the command that fixes each problem.
  It never prompts, so it also serves scripts (`--json`, `--check`) and `doctor`.
- The verbs are `add`, `rotate`, `sync` and `remove`, each scriptable with
  `-y/--assume-yes`. `setup` and `update` are removed without aliases when their
  replacements land.
- All logic lives in `exoshell.providers`, which does not print, read stdin or
  parse arguments: `gateway` (the only place that runs `openshell provider ...`),
  `definitions`, `refresh`, `status`, `ui` (a `Prompter` interface) and, later,
  flows and credential sources. Credential sources are a registry in code, so a
  profile file can never make ExOShell run a host command.
- A TUI is a later optional extra that renders `status.build_status()` and calls
  the same flows with its own prompter. This decision adds no TUI dependency.

## Consequences

- One mental model: look at `exoshell providers`, run what it suggests.
- `doctor` shows the same summary as a warning, not a failure.
- Until the verbs land, the "next" commands name the existing `setup`, `rotate`
  and `update`; they switch to the final names in the PRs that add them.
- OpenShell's own CLI stays the way to do anything generic (raw listing,
  deleting profiles, expiry flags).
- Credential expiry shown by OpenShell is not used yet: it is displayed only
  once its JSON schema is checked against the supported OpenShell release.

## References

- [Status command](../src/exoshell/commands/providers_status.py)
- [Provider core](../src/exoshell/providers/)
- [ADR-0061: single command with lazy subcommands](adr0061-lazy-modular-command-tree.md)
- [ADR-0062: semantic profile update](adr0062-semantic-provider-profile-updates.md)
