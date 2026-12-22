---
status: accepted
date: 2026-12-22
topics:
  - launcher
  - policy
  - security
---

# 80. Select shipped policies by a name the project cannot shadow

## Context

[ADR-0066](adr0066-policy-lookup-through-data-directories.md) looks for a relative
policy path in the working directory first and in the data directories second. The
documented `--policy policies/policy.yaml` therefore uses a file of that name from the
project when there is one. A cloned repository can ship it, and an agent can create it
through the project mount, which decides the policy of the next sandbox. Nothing
showed that this happened.

Options:

1. **Search the data directories first.** The same command would then ignore a
   project's file without saying so, which breaks projects that ship one on purpose.
2. **Refuse a policy inside the share.** Safe, but some projects keep a reviewed policy
   next to the code, and a source checkout of ExOShell is such a project.
3. **A separate name for shipped policies**, plus a warning for a policy in the share.

## Decision

We will use option 3.

- `builtin:NAME` in `--policy` and in the `policy` setting will resolve to
  `policies/NAME.yaml` in the data directories only. An unknown name is an error that
  lists the available ones.
- The documentation and the example configuration will use `builtin:policy`.
- The launcher will warn when the policy file, or any link on the way to it, is inside
  the shared directory.
- Path lookup stays as ADR-0066 describes.

## Consequences

- The documented commands always use a shipped policy or the user's own replacement in
  `~/.config/exoshell/policies`.
- `policies/policy.yaml` still works and can still pick up a project's file, now with
  a warning.
- In a source checkout, `builtin:policy` is the checkout's own file. Sharing that
  checkout with an agent causes the warning, because the agent can edit the file.
- A relative path that starts with `builtin:` can no longer be selected.

## References

- [Launcher](../src/exoshell/launcher.py)
- [Choose a policy](../docs/guide/configuration.md#choose-a-policy)
- [ADR-0058](adr0058-untrusted-working-directory-config.md): trust for configuration files
