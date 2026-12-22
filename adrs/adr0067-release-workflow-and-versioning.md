---
status: accepted
date: 2026-12-21
topics:
  - packaging
  - release
  - ci
---

# 67. Tag-driven release workflow and versioning

> Amended by [ADR-0070](adr0070-runtime-uid-remap-with-parameterized-keep-id.md): the
> published image is the default without a local layer, and the `image` job checks its
> UID and GID.
>
> Amended by [ADR-0083](adr0083-separate-publishing-jobs.md): building and publishing
> the image are separate jobs, and the distributions get provenance.

## Context

ExOShell is installable as a wheel ([ADR-0060](adr0060-python-package-and-entry-point.md))
and defaults to the ghcr base image ([ADR-0063](adr0063-published-base-image-and-image-build-command.md)),
whose tag is `main` for development versions and `X.Y.Z` for releases. Nothing
yet publishes a release: no PyPI upload, no `X.Y.Z` or `latest` image tags, no
GitHub release.

## Decision

- Versions follow SemVer, starting at `0.1.0`. The single source of truth is
  `__version__` in `src/exoshell/__init__.py`.
- A release is a PR that sets `__version__` to a final `X.Y.Z` and updates
  `CHANGELOG.md`. After it merges, a maintainer pushes the tag `vX.Y.Z`.
- `.github/workflows/release.yaml` runs on `v*` tags. `scripts/check-release-version.py`
  fails the run unless the tag equals `v` plus the package version and that
  version is final (no dev, pre-release or local part).
- Jobs run in order: `build` (sdist and wheel, `twine check`, wheel smoke test),
  `image` (build the base image, run tests in it, push `X.Y.Z` and `latest`),
  `pypi` (trusted publishing through OIDC, environment `pypi`), and
  `github-release` (release with the distributions attached).
- PyPI is published after the image and before the GitHub release. A PyPI version
  cannot be re-uploaded, so the steps that can still be repeated run first, and
  a failed image build never leaves a published package pointing at a missing tag.
- No long-lived credentials: PyPI uses a trusted publisher, ghcr and the release
  use the workflow's `GITHUB_TOKEN`. Distributions pass between jobs as a
  workflow artifact, so no extra third-party actions are pinned.

## Consequences

- Maintainers need a one-time PyPI pending trusted publisher and a GitHub
  environment named `pypi`; see the release checklist in `CONTRIBUTING.md`.
- A mismatched tag fails early, before anything is published.
- Re-running a partly failed release is safe up to the `pypi` job; after it, fix
  forward with a new patch version.
