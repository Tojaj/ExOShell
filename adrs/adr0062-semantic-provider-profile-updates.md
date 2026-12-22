---
status: accepted
date: 2026-12-21
topics:
  - providers
  - launcher
---

# 62. Compare provider profiles as data when updating them

> Amended by [ADR-0068](adr0068-one-providers-group-with-status-as-default.md): the
> command is now `exoshell providers sync`. Amended by
> [ADR-0077](adr0077-sync-whole-provider-profiles.md): it refreshes every field.

## Context

`scripts/update-provider-profiles.sh` merged repository definitions into live
profiles and compared the two as text. The YAML dumper's quote style and a
missing trailing newline made every profile look changed, so users saw diffs and
prompts even when nothing had changed, which hides real changes such as a new
endpoint. Options: normalize the text diff, keep the shell script and ignore the
noise, or compare parsed data.

## Decision

We will port the update to `exoshell providers update` and decide whether a
profile changed by comparing the refreshed fields (`description`, `endpoints`,
`binaries`) as parsed data, ignoring empty values the gateway adds as defaults.
An unchanged profile is reported as up to date without a prompt. A changed
profile shows a unified diff of both sides serialized by the same dumper, plus a
`widens access` warning for new endpoints, new binaries, or changed access
levels, and then asks for confirmation. `--yes` skips the prompt but not the
diff, and `--check` reports out-of-date profiles with a non-zero exit status and
changes nothing. The replaced fields and the lint-then-update sequence are
unchanged.

## Consequences

- Diffs appear only for real changes, so they can be shown by default and
  reviewed.
- A gateway-side field with a meaningful empty value is treated as absent; if
  OpenShell ever gives empty strings meaning in these fields, the comparison
  must change.
- `--check` gives later update and diagnostics commands a way to detect stale
  profiles.
- Credential placement fields are still not refreshed (see
  [ADR-0050](adr0050-target-openshell-0-1-12.md)). Amended by
  [ADR-0077](adr0077-sync-whole-provider-profiles.md): every field is refreshed.

## References

- [Command](../src/exoshell/commands/providers_sync.py)
- [Update provider profiles](../docs/integrations/manage-providers.md)
