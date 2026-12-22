---
status: accepted
date: 2026-12-22
topics:
  - ci
  - tests
  - image
---

# 75. Faster CI without caches

## Context

Most CI time went to setup and repeated work: compiling actionlint and gitleaks from
Go source on every run, installing the same dependencies in five jobs, and running
the whole test suite again inside the image. The base image was rebuilt on every push
to `main`, although at least 27 of 32 recent pushes changed nothing in it.

ADR-0045 excludes caches from CI, and ADR-0072 rebuilds the image without a cache so
that every build has current apt packages. Both choices stay. Building the image only
when its inputs change would, on its own, let packages age between changes.

## Decision

- We will build the image on `main` only when its inputs or checks change, and once a
  day on a schedule so apt packages stay current. Scheduled builds move the `main` tag
  but not the `sha-` tag of a commit.
- CI will download release binaries of actionlint and gitleaks, checked against
  SHA-256 values in the workflow. Local pre-commit hooks stay unchanged. The workflow
  fails if its versions differ from `.pre-commit-config.yaml`.
- One `checks` job will run pre-commit, mypy and the commit message check.
- CI will run the suite in parallel with `pytest-xdist`. The image will not ship it.
- Only tests marked `image` will run inside the image: those that use its agent CLIs
  or startup scripts.

## Consequences

- A security update reaches the `main` image within about a day instead of at the next
  push. GitHub disables schedules after 60 days without repository activity.
- Commits that do not change the image have no `sha-` image tag.
- A new test that depends on the image needs `pytest.mark.image`, or it runs only on
  the host. A new installed-client test file also needs an entry in the pull request
  paths of `image.yaml`.
- Nothing updates actionlint or gitleaks on its own. The `bump-exoshell-base-versions`
  skill reports new releases and updates `ci.yaml` and `.pre-commit-config.yaml`
  together.
- Tests must not depend on their order or share state outside their own directories.

## References

- [CI workflow](../.github/workflows/ci.yaml)
- [Image workflow](../.github/workflows/image.yaml)
- [ADR-0045](adr0045-unprivileged-first-phase-ci.md): unprivileged CI without caches
- [ADR-0055](adr0055-pytest-runner-in-base-image.md): pytest in the base image
- [ADR-0072](adr0072-reproducible-image-layers.md): reproducible image layers
- [GitHub: schedule event](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule)
