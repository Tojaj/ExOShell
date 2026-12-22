---
status: accepted
date: 2026-12-22
topics:
  - sandbox-image
  - packaging
---

# 73. Compress published image layers with zstd

## Context

The base image is an 849 MB download with gzip layers. gzip also unpacks slowly,
which limits pulls on a fast connection. BuildKit can write zstd layers instead.

The same image exported by BuildKit v0.35.1, and pulled with rootful Podman 4.9.3
from a registry on the same machine:

| Compression | Size | Export time | Podman pull |
|---|---|---|---|
| gzip | 844 MB | 81 s | 20–22 s |
| zstd level 3 | 806 MB | 55 s | not measured |
| zstd level 9 | 762 MB | 44 s | not measured |
| zstd level 19 | 713 MB | 91 s | 13–14 s |

`zstd:chunked` would let Podman fetch only the changed files of a layer. BuildKit
does not write it, so Podman or Skopeo would have to recompress the image after the
tests, and the layers would no longer be the ones BuildKit reproduces.

## Decision

`scripts/build-base-image.sh` will compress every layer with zstd level 19,
including the layers of the Ubuntu base image. Images are published in zstd only,
with OCI media types.

## Consequences

- Downloads shrink by about 15% and unpack faster. The build does the extra work once.
- Every layer changes once, so the first pull after this change is a full download.
- Podman is the supported runtime and reads zstd layers. Docker users need Moby 23.0
  or containerd 1.5, or newer.
- The compression level is part of what makes layers reproducible
  ([ADR-0072](adr0072-reproducible-image-layers.md)); changing it changes every layer.

## References

- [`scripts/build-base-image.sh`](../scripts/build-base-image.sh)
- [ADR-0072](adr0072-reproducible-image-layers.md): reproducible layers
- [BuildKit OCI and Docker exporters](https://docs.docker.com/build/exporters/oci-docker/)
- [Fedora: zstd:chunked change](https://fedoraproject.org/wiki/Changes/zstd:chunked), with client versions
