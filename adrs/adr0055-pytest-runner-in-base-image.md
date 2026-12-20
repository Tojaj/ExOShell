---
status: accepted
date: 2026-12-20
topics:
  - ci
  - tests
---

# 55. Run tests with pytest and ship pytest in the base image

## Context

The suite is written with `unittest` and runs through
`scripts/run-unit-tests.py`, which rejects empty suites and unexpected skips
(ADR-0045). Contributors want pytest for `-k` selection, `-x`, clearer failure
output, native subtest reporting and future reporting such as JUnit XML.

Agents often run the suite inside the ExOShell sandbox, which may have no PyPI
access. The base image already ships `pre-commit` for the same reason. Options:

1. Require pytest and expect sandboxes to install it. Fails without PyPI
   access.
2. Ship pytest in the base image next to `pre-commit`. Adds one pinned Python
   package to a general-purpose image.
3. Use pytest when installed and fall back to `unittest`. Works everywhere,
   but tests must stay `unittest`-compatible and CI must run the suite twice.

## Decision

We will use option 2. The runner requires pytest and applies the skip
allowlist and empty-suite checks to pytest's results. The base image installs
a pinned `pytest` into `/sandbox/.venv` alongside `pre-commit`, and the
version-check skill tracks `PYTEST_VERSION` on PyPI. `requirements-dev.txt`
pins the same version for hosts and CI.

## Consequences

- Contributors get pytest's selection and output; extra arguments go after
  `--` (for example `-- -k policy -x`).
- New tests may use pytest features. Existing `unittest.TestCase` tests keep
  working unchanged.
- Sandboxes from images built before this change lack pytest; the runner
  stops with an install hint until the image is rebuilt.
- Two pins (`requirements-dev.txt` and the Dockerfile) must move together.

## References

- [Test runner](../scripts/run-unit-tests.py)
- [Base image](../sandboxes/exoshell-base/Dockerfile)
- [ADR-0045](adr0045-unprivileged-first-phase-ci.md)
- [pytest unittest support](https://docs.pytest.org/en/stable/how-to/unittest.html)
