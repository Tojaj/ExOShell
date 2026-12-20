---
status: proposed
date: 2026-12-20
topics:
  - ci
  - tests
---

# 55. Run tests with pytest and fall back to unittest

## Context

The suite is written with `unittest` and runs through
`scripts/run-unit-tests.py`, which rejects empty suites and unexpected skips
(ADR-0045). Contributors want pytest for `-k` selection, `-x`, clearer failure
output and future reporting such as JUnit XML.

Agents often run the suite inside the ExOShell sandbox. The base image ships
`pre-commit` but not pytest, and the sandbox may have no PyPI access. Options:

1. Require pytest everywhere. Simple, but the suite cannot run in a sandbox
   without PyPI access unless the image installs pytest.
2. Add pytest to the base image. Couples a general-purpose image to this
   repository's development tooling.
3. Use pytest when installed and fall back to `unittest`, keeping tests in
   `unittest.TestCase` form so both runners work.

## Decision

We will use option 3. The runner prefers pytest and applies the same skip
allowlist and empty-suite checks to either runner. CI runs the suite with
pytest and again with `--runner unittest` so the fallback stays working.
Tests stay in `unittest.TestCase` form; pytest-only features (fixtures, bare
`assert` rewriting, marks) are not used in `tests/` while the fallback exists.

## Consequences

- Contributors with pytest get its selection and output; extra arguments go
  after `--` (for example `-- -k policy -x`).
- The sandbox runs the suite without network access or image changes.
- CI runs the project suite twice, adding roughly 20 seconds.
- Moving to pytest-only tests later requires installing pytest in the image
  or dropping the fallback; revisit this ADR then.

## References

- [Test runner](../scripts/run-unit-tests.py)
- [CI workflow](../.github/workflows/ci.yaml)
- [ADR-0045](adr0045-unprivileged-first-phase-ci.md)
- [pytest unittest support](https://docs.pytest.org/en/stable/how-to/unittest.html)
