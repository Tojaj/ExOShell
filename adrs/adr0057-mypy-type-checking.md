---
status: accepted
date: 2026-12-20
topics:
  - ci
  - python
---

# 57. Type-check the Python code with mypy

> Amended by [ADR-0075](adr0075-faster-ci-without-caches.md): mypy runs in the
> `checks` job instead of a separate `type-check` job.

## Context

CI had lint (ruff through pre-commit) and tests but no type checking. The
non-test Python is already largely annotated (`src/exoshell/launcher.py`
passes `mypy --strict`), and a first run found a handful of real defects, such
as a variable redefined with a different type.

Agents often run checks inside the ExOShell sandbox, which may have no PyPI
access, as with pytest (ADR-0055). Options: mypy, pyright, or no checker.
Pyright is stricter about possibly-unbound variables but needs a Node runtime,
which the repository otherwise avoids.

## Decision

We will use mypy with default strictness plus `check_untyped_defs`, targeting
Python 3.14 (ADR-0056), configured in `mypy.ini`. It checks the non-test
Python; `tests/` are out of scope for now. CI runs it as a `type-check` job
required by the aggregate `CI` check. It runs as a CI job and not a pre-commit
hook, which would check files in isolation. The base image installs pinned
`mypy` and `types-PyYAML` into `/sandbox/.venv`, and the version-check skill
tracks both pins. `requirements-dev.txt` pins the same versions.

## Consequences

- New code in the checked paths must type-check; use `# type: ignore[code]`
  with a reason only when needed (`warn_unused_ignores` is on).
- Every checked file is fully annotated, and `mypy.ini` sets
  `disallow_untyped_defs` and `disallow_incomplete_defs` so that stays true.
- Strictness can be raised per module later; `exoshell_agent.py` is ready for
  `--strict`.
- Four pins (`requirements-dev.txt` and the Dockerfile) must move together.
- Sandboxes from images built before this change lack mypy; run
  `python -m pip install -r requirements-dev.txt` instead.

## References

- [mypy configuration](../mypy.ini)
- [Base image](../sandboxes/exoshell-base/Dockerfile)
- [ADR-0055](adr0055-pytest-runner-in-base-image.md)
- [ADR-0056](adr0056-python-3-14-minimum.md)
