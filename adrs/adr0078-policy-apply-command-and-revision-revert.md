---
status: accepted
date: 2026-12-22
topics:
  - policy
  - launcher
---

# 78. Apply overlays with a command and revert to the first policy revision

## Context

Overlays ([ADR-0006](adr0006-policy-overlays-for-external-write-access.md)) were
applied by `policy-overlays/apply.py`. The script ships in the package but had no
command, so installed users had to find it, and it repeated a check that
`openshell policy lint` performs.

[ADR-0044](adr0044-sandbox-policy-source-annotations.md) made `--revert` read the
policy file named in a sandbox annotation. That file may have moved, may be on
another host, or may have changed since launch, in which case revert applies a
policy the sandbox never had. OpenShell 0.1.12 stores every policy of a sandbox
as a numbered revision. The gateway writes revision 1 when it creates the sandbox
and marks replaced revisions as superseded without deleting them.

Reading the file has one advantage: an edited policy can be tried on a running
sandbox with `--revert`.

## Decision

We will provide `exoshell policy apply` and remove the script. `--revert` will
start from the network policies in revision 1, read with
`openshell policy get NAME --rev 1 --base`, and `--base-file` will select a file
instead. The launcher will stop writing the `exoshell.policy-source-file`
annotation.

The command will run `openshell policy lint` on the composed policy. It will keep
its own check for duplicate GraphQL endpoints
([ADR-0001](adr0001-graphql-endpoint-declared-once-in-user-policy.md)), because
lint in 0.1.12 accepts them.

## Consequences

- Revert restores what the sandbox started with, from any host, and also works
  for `--no-policy` and direct OpenShell launches.
- Applying an edited policy file to a running sandbox needs `--base-file`.
- Scripts that call `policy-overlays/apply.py` must call the command. The options
  are unchanged.
- Revert depends on OpenShell keeping revision 1. If a later release prunes
  revisions, the command fails and asks for `--base-file`.

## References

- [Overlay guide](../docs/customize/overlays.md)
- [Policy revisions](https://github.com/ai-openshell/openshell/blob/v0.1.12/crates/openshell-server/src/grpc/policy.rs)
