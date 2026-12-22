---
status: accepted
date: 2026-12-22
topics:
  - sandbox-image
  - security
---

# 74. Pin the checksums of downloaded tools

> Amended by [ADR-0082](adr0082-verifiable-base-image.md): the Claude Code binary is
> downloaded directly and its checksum is pinned too.

## Context

The base image downloads seven tools directly from their release pages: Node, `gh`,
`glab`, `oc`, `oras`, `yq` and `tkn`. [ADR-0011](adr0011-pin-sandbox-cli-versions.md)
pins their versions, but the build ran whatever file the server returned for that
version. A replaced release or a compromised mirror would have gone unnoticed.

All seven projects publish SHA-256 checksums with each release. Two ways to use them:

- **Fetch the checksums during the build.** Nothing to maintain, but the list comes from
  the same place as the file. Whoever can replace one can usually replace both, so this
  mostly catches broken downloads.
- **Store the checksums in the repository.** A file that changes after it was pinned
  fails the build, and each new checksum is visible in review.

## Decision

The Dockerfile will hold a SHA-256 for each direct download and architecture, as `ARG`s
next to the version (`GH_SHA256_AMD64`, `GH_SHA256_ARM64`). Each download is checked with
`sha256sum -c` before it is unpacked or installed. The `uv` image is pinned by digest.

`check_versions.py --set PIN=VERSION` writes a version together with its published
checksums. It refuses to replace the checksum of a version that is already pinned.

`ARG`s were chosen over a separate checksum file because they need no extra file in the
build and keep each checksum beside its version.

## Consequences

- A release that changes after pinning stops the build instead of reaching users.
- Changing a version by hand without its checksums also fails the build.
- The first pin trusts what the project publishes at that moment. Signatures are not
  checked, so a release that was malicious from the start is not caught.
- Some downloads are outside this decision:
  - npm and PyPI packages are checked by npm and uv against their registry's hashes,
    which are not stored here.
  - The Claude Code installer checks its binary against Anthropic's manifest, but the
    installer script itself is not pinned.
  - apt verifies Ubuntu packages by signature.

## References

- [`sandboxes/exoshell-base/Dockerfile`](../sandboxes/exoshell-base/Dockerfile)
- [`check_versions.py`](../.agents/skills/bump-exoshell-base-versions/scripts/check_versions.py)
- [ADR-0011](adr0011-pin-sandbox-cli-versions.md): pinned tool versions
