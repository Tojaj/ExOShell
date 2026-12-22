---
status: accepted
date: 2026-12-22
topics:
  - launcher
  - providers
  - image
---

# 76. Drop compatibility with unreleased versions

## Context

ExOShell has not published a release, yet it carried code for its own earlier
states: image markers that detect images without skill and instruction import, a
migration of the old shell helper's OAuth state, and the name of the retired
`exoshell-local` image. It also guessed among several shapes of OpenShell list
output, although [ADR-0050](adr0050-target-openshell-0-1-12.md) targets 0.1.12
only. The guesses hid that the test doubles did not match the real CLI:
`provider profile list -o json` prints a plain array.

Keeping this code protects a few early checkouts. Removing it before the first
release avoids having to support it afterwards.

## Decision

We will remove the image markers and their shell wrappers, the OAuth state
migration, the `exoshell-local` entry in `exoshell uninstall`
(amending [ADR-0070](adr0070-runtime-uid-remap-with-parameterized-keep-id.md)),
and the support for provider profiles with `discovery` but no `credentials`,
which OpenShell rejects. We will accept only the documented 0.1.12 output shapes
and report anything else as an error. `exoshell uninstall` will follow every
page of the sandbox list.

## Consequences

- An image derived from an old base ignores requested skills and instructions
  instead of failing with a clear message. The upgrade guide says to rebuild.
- Users of the old Atlassian shell helper authorize once more and delete its
  state file themselves.
- A new OpenShell release that changes its output fails visibly, which the
  release migration must handle.

## References

- [Upgrade guide](../docs/guide/upgrade.md)
- [OpenShell CLI output](https://github.com/ai-openshell/openshell/blob/v0.1.12/crates/openshell-cli/src/output.rs)
