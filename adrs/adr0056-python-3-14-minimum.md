---
status: accepted
date: 2026-12-20
topics:
  - ci
  - tests
---

# 56. Require Python 3.14 on hosts and test only 3.14

## Context

The launcher and gateway helpers documented Python 3.11 or newer, and CI
(ADR-0045) tested 3.11. The ExOShell base image runs its helpers on Python
3.14, and maintainers' hosts run 3.14 or newer, so 3.11 was the one version
nobody used. Options:

1. Keep the 3.11 minimum and test both 3.11 and 3.14.
2. Keep the 3.11 minimum but test only 3.14, leaving older versions untested.
3. Raise the documented minimum to 3.14 and test only 3.14.

Option 3 drops hosts whose system Python is older, such as Ubuntu 24.04
(3.12), unless they install a newer interpreter (for example with uv).

## Decision

We will require Python 3.14 or newer for the launcher, provider helpers and
local checks, and run CI on 3.14 only. Ruff keeps `target-version = "py311"`
for now: it only limits which syntax we use, and raising it would rewrite
`except (A, B):` into the unparenthesized form across the code.

## Consequences

- Docs, the spec and CI agree on one supported version that matches the
  image.
- CI needs no version matrix.
- Users on hosts with older Python must install 3.14 to run the launcher.
- Raising Ruff's target later is a separate formatting-only change.

## References

- [CI workflow](../.github/workflows/ci.yaml)
- [Get started](../docs/get-started.md)
- [ADR-0045](adr0045-unprivileged-first-phase-ci.md)
