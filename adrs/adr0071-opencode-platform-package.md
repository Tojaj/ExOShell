---
status: accepted
date: 2026-12-22
topics:
  - sandbox-image
---

# 71. Install OpenCode from its npm platform package

## Context

[ADR-0040](adr0040-opencode-v2-migration.md) installs `@opencode/cli`, a wrapper
whose optional dependencies are one package per platform. Those packages declare
`os` and `cpu` but no `libc`, and npm cannot filter on AVX2, so x64 Linux gets four
builds of about 270 MB: glibc, musl, and a baseline variant of each. The
postinstall script hard-links one to `@opencode/cli/bin/opencode.exe`; the other
three are never run. In version 2.6.4 they are about 390 MB of the compressed
image.

Options:

1. **Delete the spare packages after the install.** Small image, but the build
   still downloads all four.
2. **`npm install --omit=optional`.** Tested with `npm install -g`: it still
   installed all four.
3. **The `opencode.ai/v2/install` script.** Downloads one build from the same npm
   packages, but always into `~/.opencode/bin`, without an integrity check, and the
   script itself is not pinned.
4. **Install `@opencode/cli-linux-<arch>` directly.** One download, with npm's
   integrity check. The package has no `bin` entry, so the image creates the links.

## Decision

We will install `@opencode/cli-linux-x64` or `@opencode/cli-linux-arm64` at
`OPENCODE_VERSION` and link `/usr/bin/opencode` and `/usr/local/bin/opencode` to its
`bin/opencode`. This replaces the install layout in ADR-0040; the rest of that
record stands.

## Consequences

- The executable is `/usr/lib/node_modules/@opencode/cli-linux-<arch>/bin/opencode`.
  Policies and profiles already allow `/usr/lib/node_modules/@opencode/**`, so they
  do not change. A custom policy that lists only `@opencode/cli/bin/opencode.exe`
  must add that pattern.
- x64 images always carry the AVX2 build, where the postinstall script chose by the
  build machine's CPU. A host without AVX2 needs the `-baseline` package in a derived
  image.
- The `opencode2` alias is gone.
- The version checker still follows `@opencode/cli` releases and confirms that both
  platform packages are listed. The wrapper's own `bin` layout no longer matters.

## References

- [`sandboxes/exoshell-base/Dockerfile`](../sandboxes/exoshell-base/Dockerfile)
- [ADR-0011](adr0011-pin-sandbox-cli-versions.md): pinned CLI versions
- [ADR-0040](adr0040-opencode-v2-migration.md): OpenCode 2 migration
- [OpenCode install script](https://opencode.ai/v2/install)
