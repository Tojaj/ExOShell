---
status: accepted
date: 2026-12-21
topics:
  - packaging
  - launcher
---

# 65. Provide `exoshell uninstall` and built-in shell completion

> Amended by [ADR-0076](adr0076-drop-pre-release-compatibility.md): uninstall no
> longer removes `exoshell-local` images.

## Context

Removing the package leaves behind what ExOShell created outside it: labelled
sandboxes, provider instances with stored credentials, imported profiles, images
in the user's Podman store, and state files. Package managers cannot clean these
up (pipx and uv run no removal hooks; an RPM must not reach into home
directories or the gateway). Completion has a related constraint: the
subcommand dispatcher ([ADR-0061](adr0061-lazy-modular-command-tree.md)) hands
arguments to modules that parse their own arguments, so a library such as
`argcomplete`, which needs one top-level `argparse` parser, does not fit without
changing that design.

## Decision

We will add `exoshell uninstall`, run before removing the package. It lists and
removes, group by group after a question, sandboxes labelled
`managed-by=exoshell`, provider instances whose type is an ExOShell profile,
imported ExOShell profiles, the local, checkout-built, and ghcr base images, and
the state files. `--dry-run` only lists. `--yes` skips questions but keeps
provider instances and profiles (they hold credentials) unless
`--include-providers` is added. Instances are deleted before profiles. User
configuration, the gateway, and Podman are never touched.

We will implement completion in ExOShell: `exoshell __complete -- WORDS` prints
candidates and `exoshell completion bash|zsh` prints the shell glue. Commands
come from the registry, options and their choices from each command's
`build_parser()`, and profile IDs from the local definitions only, so no
OpenShell call is made. Command modules therefore expose `build_parser()`.

## Consequences

- Uninstalling is explicit and reviewable, and it cannot delete other users'
  or custom (non-ExOShell) providers, profiles, or images.
- Completion has no dependency and works for the existing dispatcher; it covers
  bash and zsh, not fish.
- A new command needs a `build_parser()` to get option completion; a test
  checks that every registered command has one.
- Completion cannot offer values that need OpenShell, such as live provider
  instance names, until a command needs them.

## References

- [Uninstall](../src/exoshell/commands/uninstall.py)
- [Completion](../src/exoshell/completion.py)
- [Upgrade and uninstall guide](../docs/guide/upgrade.md)
