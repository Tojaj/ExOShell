---
status: accepted
date: 2026-12-21
topics:
  - packaging
  - launcher
---

# 64. Record setup versions and provide `exoshell doctor` and `exoshell update`

> Amended by [ADR-0070](adr0070-runtime-uid-remap-with-parameterized-keep-id.md): the
> image step pulls the published image instead of rebuilding a local one.

## Context

Upgrading the ExOShell package does not rebuild the local image or refresh the
provider profiles already imported into the gateway, and nothing tells the user.
Package managers cannot do either step: both need the user's Podman store and
gateway. Options: do the work in package install hooks (not run by pipx or uv,
and wrong for a per-user, per-gateway setup); ask users to remember a checklist;
record what was last done and tell the user when it is behind.

## Decision

We will record, in `$XDG_STATE_HOME/exoshell/stamp.toml`, the package version that
last built the default local image and the version that last left every provider
profile up to date. A stamp written by a full, successful run is the only thing
that updates it; partial runs (selected profiles, declined or failed updates,
custom image tags) do not. When the launcher starts and a recorded step predates
the running version, it prints a one-line notice on stderr. A missing stamp is
silent.

`exoshell update` repeats the two steps after a package upgrade, asking before
each (`--yes` skips questions, `--no-image` and `--no-providers` skip steps).
`exoshell doctor` reports Python, Podman, OpenShell version and gateway, the local
image, and the stamps, exits 1 on failures, and treats other findings as
warnings. The OpenShell version is compared with a constant in
`exoshell.compat`, updated with each OpenShell migration.

## Consequences

- Upgrades produce a visible, actionable reminder without any background work.
- Development builds share one placeholder version, so they never trigger the
  reminder; releases will.
- The stamp is advisory: deleting it loses only the reminder, and write errors
  are ignored.
- `update` does not upgrade the package or OpenShell, and rebuilds only the
  default image.
- One more constant must be bumped on OpenShell migrations; the migration skill
  lists it.

## References

- [State module](../src/exoshell/state.py)
- [Doctor](../src/exoshell/commands/doctor.py) and [update](../src/exoshell/commands/update.py)
- [Upgrade guide](../docs/guide/upgrade.md)
- [ADR-0063: image build](adr0063-published-base-image-and-image-build-command.md)
