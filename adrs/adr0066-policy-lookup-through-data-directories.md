---
status: accepted
date: 2026-12-21
topics:
  - launcher
  - policy
  - packaging
---

# 66. Look up a missing relative policy path in the data directories

> Amended by [ADR-0078](adr0078-policy-apply-command-and-revision-revert.md): the
> resolved path is no longer recorded on the sandbox.
>
> Amended by [ADR-0080](adr0080-builtin-policy-names.md): `builtin:NAME` skips the
> working directory, and a policy inside the share causes a warning.

## Context

[ADR-0035](adr0035-explicit-launcher-policy-selection.md) requires the user to
select a policy and deferred "installed-policy lookup" until an installer and its
policy locations existed. They now do ([ADR-0059](adr0059-layered-data-directories.md),
[ADR-0060](adr0060-python-package-and-entry-point.md)). Every documented command
uses `--policy policies/policy.yaml`, which resolves against the current
directory and fails outside a checkout. Options: automatically choose a default
policy when none is selected (rejected by ADR-0035); introduce policy names such
as `--policy default` (a second syntax and a rename of the shipped file); or keep
the path syntax and add data directories as a fallback location.

## Decision

We will keep explicit selection and the path syntax, and resolve a relative
policy path in this order: the location it names relative to the current directory
(or the configuration file's directory), then the same relative path in each
ExOShell data directory. The first existing regular file wins. Absolute paths, `~`
paths, and paths containing `..` are used exactly as given and never searched.
Omitting the policy remains an error unless `--no-policy` is given.

## Consequences

- Documented commands work from an installed package with no edits, and a file in
  the user's data directory replaces the bundled policy of the same name.
- A policy file in the working directory still takes precedence, so behavior in a
  checkout is unchanged. A project that ships its own `policies/policy.yaml`
  keeps using it, as before; the working-directory trust rules of
  [ADR-0058](adr0058-untrusted-working-directory-config.md) apply to configuration
  files, not to this lookup, because the fallback only reads trusted locations.
- Where a policy came from is visible in the sandbox annotation
  ([ADR-0044](adr0044-sandbox-policy-source-annotations.md)), which records the
  resolved path.

## References

- [Launcher](../src/exoshell/launcher.py)
- [Data directory lookup](../src/exoshell/paths.py)
- [Choose a policy](../docs/guide/configuration.md#choose-a-policy)
