---
status: accepted
date: 2026-12-13
topics:
  - sandbox-image
  - opencode
---

# 52. Vendor OpenCode plugins via global discovery

## Context

The base image ships OpenCode with a pinned TUI plugin
(`opencode-v2-double-ctrl-c`): first `Ctrl+C` never quits (it stashes typed
text or interrupts a running turn), second press within the window exits.

OpenCode discovers plugin package directories automatically under
`.opencode/plugins/` (project) and `~/.config/opencode/plugins/` (global)
with no config entry. Separately, `cli.json` accepts a `"plugins"` array, and
`opencode plugin add` manages cached package plugins; on startup OpenCode
loads cached packages immediately and installs or checks missing and
unpinned packages in the background.

Three installation paths were available:

- Global npm install (`npm install -g <plugin>`) plus a bare `"plugins"`
  spec in `cli.json`. The package lands in `/usr/lib/node_modules/…`, which
  the plugin loader never reads, so the bare spec stays unresolved.
- `opencode plugin add` at build time to warm the package cache. The cache
  lives under writable agent state and the bare spec still triggers update
  checks against the registry.
- Vendoring the pinned package source into global discovery at
  `/sandbox/.config/opencode/plugins/<name>/`, with no `cli.json` entry.

The first path was tried first. Every TUI start stalled on
`Loading plugins…` for dozens of seconds and emitted hundreds of
`registry.npmjs.org` GETs, starting with `opencode-v2-double-ctrl-c` and
`@opencode/plugin` and fanning out to `@opencode/theme`, `@opentui/*`,
`solid-js`, `vite`, `electron`, and more, even though the plugin itself has
zero runtime dependencies. A bare project directory (including a symlink)
under `.opencode/plugins/` loaded the same plugin instantly with no config
change and no registry traffic.

## Decision

We will vendor pinned OpenCode plugins into global discovery. The Dockerfile
will fetch the pinned tarball once at build time (`npm pack
<name>@${OPENCODE_DOUBLE_CTRL_C_VERSION}`), unpack it to
`/sandbox/.config/opencode/plugins/<name>/` owned by `sandbox`, and verify
the unpacked `package.json` version matches the pin. We will not install
plugins with `npm install -g` and will not list bare npm specs in `cli.json`;
upstream plugin defaults apply with no config entry. The `*_VERSION` `ARG`
plus `check_versions.py` npm tracking remains the single version source and
now drives refreshing the vendored copy.

## Consequences

### Positive

- TUI starts instantly with the plugin active; no runtime registry lookups.
- No `policy.yaml` change: the plugin is read from
  `/sandbox/.config/opencode`, already writable, while `/usr` stays
  read-only.
- Reproducible pinned builds; version bumps flow through the existing
  `bump-exoshell-base-versions` checker.
- The vendoring layer sits after the `opencode.json`/`cli.json` copies, so a
  plugin version bump does not invalidate earlier CLI install layers.

### Negative

- The vendored copy must be refreshed on each bump; the npm tarball is the
  refresh source.
- `cli.json` carries no visible plugin marker; discoverability moves to the
  base-image `README` and this record.

## References

- [Dockerfile](../sandboxes/exoshell-base/Dockerfile)
- [cli.json](../sandboxes/exoshell-base/cli.json)
- [Base-image README](../sandboxes/exoshell-base/README.md)
- [Version checker](../.agents/skills/bump-exoshell-base-versions/scripts/check_versions.py)
- [ADR-0011](adr0011-pin-sandbox-cli-versions.md)
- [ADR-0040](adr0040-opencode-v2-migration.md)
- [OpenCode plugins](https://opencode.ai/docs/plugins/)
