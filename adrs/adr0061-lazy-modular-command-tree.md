---
status: accepted
date: 2026-12-21
topics:
  - launcher
  - packaging
---

# 61. Provide one `exoshell` command with lazily loaded subcommands

> Amended by [ADR-0068](adr0068-one-providers-group-with-status-as-default.md), which
> replaces `providers setup`. `bin/exoshell` replaces `run-exoshell-agent.sh` in a
> checkout.

## Context

Users ran three unrelated entry points: the launcher, `setup-providers.py` and
`rotate-provider-secrets.py`, each with its own invocation and checkout-relative
location. Packaging ([ADR-0060](adr0060-python-package-and-entry-point.md)) needs
one installed command that can grow, such as provider updates, image builds, and
diagnostics. Options: a single `argparse` tree with nested subparsers, a plugin
mechanism based on package entry points, or a small registry that dispatches to
modules that parse their own arguments.

## Decision

We will provide `exoshell <command> [<subcommand>]`. Commands are listed in a
registry (`exoshell.commands.COMMANDS`) and are modules with
`main(argv) -> int` that own their argument parsing. The dispatcher matches the
longest command name, imports only that module, and passes the remaining
arguments. The initial commands are `agent` (the launcher),
`providers setup`, and `providers rotate`, moved into the package as they were.
Adding a command takes one module and one registry entry.

Bare `exoshell` prints usage; there is no implicit alias to `agent`.
`run-exoshell-agent.sh` runs `exoshell agent` from a checkout. Development
scripts such as `scripts/run-unit-tests.py` stay outside the command tree.

## Consequences

- `exoshell --help` and dispatch do not import PyYAML or other command
  dependencies.
- Each command keeps its own parser and `prog`, so help names the full command.
- The two provider commands stay separate until they are unified in a follow-up
  (superseded in part by [ADR-0068](adr0068-one-providers-group-with-status-as-default.md)).
- Entry-point plugins from other packages are possible later by extending the
  registry lookup; they are not implemented.
- Documentation now says `exoshell agent`, and users of the old script names
  must switch.

## References

- [Dispatcher](../src/exoshell/cli.py)
- [Registry](../src/exoshell/commands/__init__.py)
- [ADR-0060: package and entry point](adr0060-python-package-and-entry-point.md)
