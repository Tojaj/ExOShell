#!/usr/bin/bash
# Build the base image reproducibly for publishing (ADR-0072).
#
#   scripts/build-base-image.sh ARCHIVE TAG
#
# Writes ARCHIVE, which `docker load` reads and `skopeo copy oci-archive:ARCHIVE`
# pushes without recompressing. Every step runs again, so apt packages are current,
# but a step that produces the same files yields the same layer digest and users
# do not download that layer again.
set -euo pipefail

if [[ $# -ne 2 ]]; then
  echo "usage: $0 ARCHIVE TAG" >&2
  exit 2
fi
archive=$1
tag=$2
root="$(cd "$(dirname "$0")/.." && pwd)"

# Changing any of these values changes every layer once. The epoch replaces newer
# file timestamps and is the image's creation date. The BuildKit version decides how
# layers are packed and compressed. zstd layers are smaller than gzip ones and
# unpack faster; they need OCI media types (ADR-0073).
epoch=1767225600 # 2026-01-01T00:00:00Z
buildkit=moby/buildkit:v0.35.1@sha256:baf6138eb8c37644800c7c913fba051e840ebb9ba13eaf92d92ef9a1712d0b4c
compression=compression=zstd,compression-level=19,force-compression=true,oci-mediatypes=true

builder="exoshell-base-$$"
trap 'docker buildx rm --force "$builder" >/dev/null 2>&1 || true' EXIT
docker buildx create --name "$builder" --driver docker-container \
  --driver-opt "image=$buildkit" >/dev/null

docker buildx build \
  --builder "$builder" \
  --no-cache \
  --platform linux/amd64 \
  --provenance=false \
  --build-arg "SOURCE_DATE_EPOCH=$epoch" \
  --label "org.opencontainers.image.revision=$(git -C "$root" rev-parse HEAD)" \
  --tag "$tag" \
  --output "type=docker,dest=$archive,rewrite-timestamp=true,$compression" \
  "$root/sandboxes/exoshell-base"
