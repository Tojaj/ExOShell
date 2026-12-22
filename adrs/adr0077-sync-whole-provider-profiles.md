---
status: accepted
date: 2026-12-22
topics:
  - providers
---

# 77. Sync whole provider profiles

## Context

[ADR-0062](adr0062-semantic-provider-profile-updates.md) made `exoshell providers
sync` compare profiles as data but kept replacing only `description`,
`endpoints` and `binaries`. A definition that changes a credential needed a
manual export, edit and update, and `sync` reported such a profile as up to date.

OpenShell 0.1.12 has no such limit. `provider profile update` replaces the
stored profile when the `resource_version` matches and validates the result
against attached sandboxes. An exported profile differs from the imported
definition only in `resource_version`, `source` and `scope`, plus empty defaults.
We checked this for all shipped profiles against a 0.1.12 gateway.

## Decision

We will replace the whole profile with the definition. We will keep the three
gateway fields and any annotation the definition does not set. A definition must
still have `description`, `endpoints` and `binaries`, so that an incomplete file
cannot remove access. `sync` will print a separate warning for each added,
removed or changed credential, because it affects every instance of the profile.

## Consequences

- One command applies every definition change; profiles with an outdated
  credential definition now show as stale.
- Local gateway edits to any field are overwritten. The diff shows them before
  the user confirms.
- A new required credential leaves existing instances incomplete until the user
  adds it; `exoshell providers` reports that.
- A new gateway-owned field in a later OpenShell release would appear as a
  permanent difference and must be added to the list.

## References

- [Manage providers](../docs/integrations/manage-providers.md)
- [Profile update handler](https://github.com/ai-openshell/openshell/blob/v0.1.12/crates/openshell-server/src/grpc/provider.rs)
