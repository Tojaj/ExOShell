---
status: accepted
date: 2026-12-22
topics:
  - sandbox-image
  - packaging
---

# 72. Publish the base image with reproducible layers

## Context

CI builds the base image from scratch on every push to `main`. File timestamps,
logs and caches differ each time, so nearly every layer got a new digest and users
downloaded the whole image (855 MB) for any update. Only the Ubuntu base layers and
one small layer were shared between published images.

Options:

1. **Registry build cache** (`--cache-from`/`--cache-to`). Unchanged steps are
   skipped and keep their layers. `apt` steps are skipped too, so packages stop
   receiving security updates until something above them changes or a scheduled build
   ignores the cache. A changed step also rebuilds every step after it.
2. **Reproducible layers.** Every step runs on every build, but the same files
   produce the same digest.

Two clean builds with only fixed timestamps still differed in 14 layers. The
differences were all npm, apt and dpkg logs, npm, uv, Node and ldconfig caches,
Python bytecode, a random `gh` device ID, and a `glab` config file with the
current time. The tools themselves were identical.

## Decision

We will use option 2 without a cache, so packages are fresh in every build.

- `scripts/build-base-image.sh` builds with BuildKit, a fixed `SOURCE_DATE_EPOCH`
  and `rewrite-timestamp=true`. It pins BuildKit, which determines how layers are
  packed, and passes `--no-cache`. Both publishing workflows use it.
- Steps that run a package manager or CLI mount tmpfs over `/root`, `/tmp` and, for
  apt, `/var/log`, the ldconfig cache and the package lists.
- The apt packages share one layer, because every apt step rewrites the dpkg status
  file. Only the `gh` package keeps its own.
- CI pushes the tested archive with `skopeo copy --preserve-digests` and reports the
  layers that differ from the published `main` image.

## Consequences

- With the pins and Ubuntu packages unchanged, two clean builds produced identical
  layers. After a Claude Code version change, Podman 4.9.3 downloaded 163 MB instead
  of 845 MB.
- An Ubuntu package update changes the apt layer and the `gh` layer.
- The first image built this way, and any later change of the epoch, BuildKit pin or
  Ubuntu base, changes all or most layers once.
- The image's creation date is the fixed epoch. The
  `org.opencontainers.image.revision` label identifies the source commit.
- A new step that stores a log or timestamp silently makes its layer change on every
  build. The CI report makes that visible, but does not fail the build.
- `podman build` and `build.sh` still work for local images; those are not
  reproducible unless built with the script.
- **Possible improvement:** add the registry cache from option 1 to shorten CI
  builds. It would need a regular build without the cache to keep apt packages
  current.

## References

- [`scripts/build-base-image.sh`](../scripts/build-base-image.sh)
- [`scripts/compare-image-layers.sh`](../scripts/compare-image-layers.sh)
- [`sandboxes/exoshell-base/Dockerfile`](../sandboxes/exoshell-base/Dockerfile)
- [ADR-0051](adr0051-nvcr-minimal-base-image.md): base image
- [ADR-0067](adr0067-release-workflow-and-versioning.md): release workflow
- [ADR-0075](adr0075-faster-ci-without-caches.md): builds on `main` only when the image changes, plus a daily build
- [Docker: reproducible builds](https://docs.docker.com/build/building/reproducible-builds/)
