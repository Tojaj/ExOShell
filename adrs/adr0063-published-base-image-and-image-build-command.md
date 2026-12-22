---
status: superseded
superseded-by: adr0070-runtime-uid-remap-with-parameterized-keep-id.md
date: 2026-12-21
topics:
  - packaging
  - images
---

# 63. Layer the local ownership image over the published base with `exoshell image build`

> Superseded by [ADR-0070](adr0070-runtime-uid-remap-with-parameterized-keep-id.md).

## Context

Every install built both the base image (several minutes, installs the agent
CLIs) and the UID-remap layer from a checkout through `build.sh`. A packaged
install has no checkout, and the base image is already published to ghcr
([PR 52](https://github.com/Tojaj/ExOShell/pull/52)). The UID layer must stay
local because it embeds the host UID and GID
([ADR-0015](adr0015-host-uid-remap-not-keep-id.md)). Options for the layer:
keep shell scripts in a checkout; build it at sandbox start (an open
investigation, issue #64); or provide a command that builds it from a
Dockerfile shipped in the package.

## Decision

We will add `exoshell image build`. It layers the packaged
`sandboxes/local-user` Dockerfile over a base image, passing the host UID and
GID, and tags the result `localhost/exoshell-local:latest`, which remains the
launcher's default image. The default base is
`ghcr.io/tojaj/exoshell-base:<tag>`: the tag is the package version for releases
and `main` for development versions. Registry bases are pulled when a newer one
exists. `--base-image` and `--tag` choose other images, and `--from-checkout`
first builds the base from `sandboxes/exoshell-base` in a source checkout.
`build.sh` remains as a checkout wrapper for `--from-checkout`;
`sandboxes/local-user/build.sh` is removed. The local-user Dockerfile ships in
the wheel; the base image build context does not.

## Consequences

- A packaged install needs only Podman and a pull from ghcr; a checkout can still
  build everything locally.
- The ghcr package must be readable by the user (public, or `podman login`).
- Release image tags (`X.Y.Z`) do not exist yet; until the release workflow
  publishes them, only development versions resolve to a published tag.
- The layer is rebuilt on demand; a later `exoshell update` and `doctor` can detect
  a stale one.
- If issue #64 shows the remap can happen at sandbox start, this command and the
  local layer can be retired.

## References

- Command: `src/exoshell/commands/image.py` (removed)
- [Image names](../src/exoshell/images.py)
- Local user image: `sandboxes/local-user` (removed)
- [ADR-0015: host UID remap](adr0015-host-uid-remap-not-keep-id.md)
