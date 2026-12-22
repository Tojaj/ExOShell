---
status: accepted
date: 2026-12-21
topics:
  - packaging
  - launcher
  - customization
---

# 59. Look up data files in layered user, system, and bundled directories

> Amended by [ADR-0066](adr0066-policy-lookup-through-data-directories.md): relative
> policy paths are now looked up in the data directories too.

## Context

Provider profiles and policy overlays are found relative to the repository
checkout (`Path(__file__).parents[1]`). That works only from a clone. Packaging
ExOShell for PyPI or an RPM needs system-wide defaults that users can override
with their own files. [ADR-0034](adr0034-launcher-config-discovery.md) already
selects a single launcher configuration from the working directory, the user
directory, then `/etc/exoshell`, without merging. Options for data files:

- Keep checkout-relative paths: no work, but nothing installable.
- Merge same-named files across layers: flexible, but hard to reason about and
  hard to review for a security tool.
- Override by name across an ordered search path: simple and consistent with
  ADR-0034.

## Decision

We will search data directories in this order and use the first file with a
given name: `$EXOSHELL_DATA_DIRS` (absolute entries only), the user directory
`$XDG_CONFIG_HOME/exoshell` (default `~/.config/exoshell`), the source checkout
when running from one, `/etc/exoshell`, `/usr/share/exoshell`, then the bundled
data next to the code. Each kind of data lives in a subdirectory
(`provider-profiles/`, `policy-overlays/`).

Provider profiles and overlays are additive: the directory contents are the
union across layers, and a higher layer shadows a lower one only for the same
file name. Files are never merged. The working directory is not searched,
because it is not trusted ([ADR-0058](adr0058-untrusted-working-directory-config.md)).
`--profile-dir` and explicit overlay paths keep bypassing the search.
Lookup lives in one module, `src/exoshell/paths.py`, which the packaging
work will move into the package.

## Consequences

- Behaviour from a checkout is unchanged unless the user or system directories
  hold same-named files.
- A user file can silently shadow a bundled profile of the same name. Commands
  that show paths (`setup-providers`) make the chosen file visible.
- Merging can be added later without changing the search order.
- The launcher's `--policy` default and the `policies/` directory are not yet
  resolved through this search; that follows with the CLI work.

## References

- [Lookup module](../src/exoshell/paths.py)
- [ADR-0034: launcher configuration discovery](adr0034-launcher-config-discovery.md)
- [XDG Base Directory Specification](https://specifications.freedesktop.org/basedir/)
