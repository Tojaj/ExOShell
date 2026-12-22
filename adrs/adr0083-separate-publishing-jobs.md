---
status: accepted
date: 2026-12-22
topics:
  - ci
  - release
  - security
---

# 83. Publish from jobs that run no project code

## Context

One job built the image, ran the tests in it and pushed it, all with `packages: write`.
Any code in that chain, such as a build step or a test dependency, could have used the
token. Pull requests from branches of this repository got the same permission. In the
release workflow ([ADR-0067](adr0067-release-workflow-and-versioning.md)), the build and
PyPI jobs installed tools whose indirect dependencies were not pinned, and the PyPI job
did so while it could request the PyPI identity token.

Options: keep single jobs and rely on step order, which does not protect the token; or
split the jobs and hand the image over as a workflow artifact.

## Decision

- Build jobs will have read access only. They upload the image archive before the tests
  run and report its digest as a job output.
- Publishing jobs will not check out the repository or run the image. They download the
  archive, compare its digest, attest it and push it.
- Release build tools will come from `requirements-release.txt`, which locks every
  package by hash. The build runs without isolation so that the build backend is locked
  too. CI builds its wheel the same way, so a stale lock fails before a release.
- The PyPI job will install `uv` from a wheel pinned by hash.
- The wheel and sdist will get provenance in a job of their own.

## Consequences

- Publishing takes a few minutes longer, because the image is uploaded and downloaded
  once more. The artifact is deleted after a day.
- Changing `build`, `twine` or `hatchling` means editing `requirements-release.in` and
  regenerating the lock. The command is in that file.
- A workflow on another branch can still request `packages: write`. Splitting the jobs
  does not stop someone with write access; checking the provenance does
  ([ADR-0082](adr0082-verifiable-base-image.md)).
- The smoke test installs PyYAML without a lock, so it runs after the distributions are
  uploaded.

## References

- [Image workflow](../.github/workflows/image.yaml)
- [Release workflow](../.github/workflows/release.yaml)
- [`requirements-release.in`](../requirements-release.in)
