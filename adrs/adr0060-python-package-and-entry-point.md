---
status: proposed
date: 2026-12-21
topics:
  - packaging
  - launcher
---

# 60. Ship the launcher as a Python package with an `exoshell` command

## Context

The launcher was a script run from a checkout through `run-exoshell-agent.sh`.
Installing it elsewhere (PyPI, later an RPM) needs an importable package, a
console script, and the data files it reads. Options considered: keep scripts
and copy them to a prefix with an install script; publish a package with a
console script and data inside the wheel; ship only a container. The launcher
drives Podman, OpenShell, and host paths, so a container would defeat its
purpose.

## Decision

We will publish a `exoshell` Python package built with Hatchling, using a
`src/` layout. The launcher moves to `src/exoshell/launcher.py` and the lookup
module to `src/exoshell/paths.py`. The `exoshell` console script currently runs
the launcher unchanged; a modular command tree replaces that delegation later
without changing the entry point.

Data directories (`policies/`, `provider-profiles/`, `policy-overlays/`) stay at
the repository root and are copied into the wheel under `exoshell/data/`, so
there is one source of truth. `exoshell.paths` uses that directory when it
exists and the repository root otherwise ([ADR-0059](adr0059-layered-data-directories.md)).
`run-exoshell-agent.sh` stays as a development and compatibility shim that puts
`src/` on `PYTHONPATH`. The minimum Python version stays 3.14
([ADR-0056](adr0056-python-3-14-minimum.md)). CI builds the wheel and smoke-tests
it in a clean virtual environment.

Amended 2026-12-22: the shim is removed. `bin/exoshell` runs every command from a
checkout.

## Consequences

- A checkout still runs without installing, and an editable install works.
- The wheel carries a copy of the data files; the version is read from
  `src/exoshell/__init__.py` and is a development placeholder until the release
  scheme is decided.
- Supporting scripts still import the package through a `src/` path insert until
  they become commands.
- The sandbox image build context and the UID layer are not packaged yet.
- PyPI publishing, image tags tied to the package version, and the RPM follow.

## References

- [Package metadata](../pyproject.toml)
- [Launcher](../src/exoshell/launcher.py)
- [ADR-0059: layered data directories](adr0059-layered-data-directories.md)
