# Changelog

All notable changes are recorded here. The project follows
[Semantic Versioning](https://semver.org/) and the format follows
[Keep a Changelog](https://keepachangelog.com/).

## [Unreleased]

### Added

- `policies/permissive.yaml`, an opt-in policy for trusted workloads. It adds Google,
  GitHub and GitLab.com writes to the baseline (ADR-0079).
- Policy overlays for Google writes: `google-calendar`, `google-docs-drive`,
  `google-gmail-drafts` and `google-gmail-send`.
- `exoshell doctor` checks that the Podman API socket the gateway uses accepts
  connections.
- `exoshell policy apply` adds policy overlays to a running sandbox and reverts them.
  It replaces `policy-overlays/apply.py` and has the same options. `--revert` now
  restores the policy the sandbox was created with (ADR-0078).

- `--policy builtin:NAME` selects a shipped policy and never one from the project
  (ADR-0080).
- `exoshell image pull` verifies with `gh`, without a GitHub login, that this project's
  workflow built the image. `--no-verify` skips the check (ADR-0082). Published images and release files get build provenance.
- Every base image build is scanned for known vulnerabilities.

### Security

- The trust prompt shows every setting of a configuration and escapes control
  characters, and the launcher hashes the same bytes it parses.
- Skills and instructions are refused when a link in the shared directory leads outside
  it (ADR-0081).
- The launcher warns when the policy is inside the shared directory (ADR-0080).
- Claude Code is downloaded with a pinned checksum instead of by an install script.
- The image and releases are published by jobs that run no project code (ADR-0083).

### Removed

- Compatibility with versions from before the first release: images without the
  current label, the old Atlassian OAuth file and old local image names (ADR-0076).
  Update the image and the `exoshell` command together. The upgrade guide lists the
  steps.
- `run-exoshell-agent.sh`; use `bin/exoshell agent` in a checkout. The forwarding
  pages `CUSTOMIZATION.md` and `providers.md` and the OpenShell 0.1.5 guide are gone too.
- The GitHub and GitLab profiles no longer admit the `goose` and `pi` agents, which the
  image does not contain.
- `exoshell image build` and the `sandboxes/local-user` layer. The published image
  is the default and the gateway's `userns = "keep-id:uid=1000,gid=1000"` maps
  your host user onto its `sandbox` account (ADR-0070). `./build.sh` now only
  builds the base image from a checkout. See the upgrade guide to move off the
  old `exoshell-local` image.

### Changed

- Google API writes are blocked by default. The `exoshell-gws-cli` provider grants
  read-only access for `gws`, and the baseline policy no longer lists the Google API
  hosts. Run `exoshell providers sync` and remove `*.googleapis.com` rows from custom
  policies (ADR-0079).
- `exoshell providers sync` updates every field of a profile, not only its rules and
  binaries, and warns when a credential changes (ADR-0077).
- `exoshell providers rotate` also asks for required credentials that are missing.
- The `main` base image is rebuilt when it changes and once a day, instead of on every
  push. Only commits that change the image get a `sha-` tag (ADR-0075).
- The base image build checks every directly downloaded tool against a SHA-256 stored
  in the Dockerfile, and pins the `uv` image by digest (ADR-0074).
- In the base image, `/usr/local/bin/python3` and `/usr/bin/python3` link to the
  uv-managed interpreter, so they keep working when `/sandbox/.venv` is deleted.
- Published base images use zstd-compressed layers, which are about 15% smaller and
  unpack faster (ADR-0073). Pulling them with Docker needs version 23.0 or newer.
- Published base images have reproducible layers, so `exoshell image pull` downloads
  only the tools and packages that changed (ADR-0072). The image's creation date is
  now a fixed value; the `org.opencontainers.image.revision` label names the commit.
- The base image no longer includes Node's C headers (`/usr/include/node`). A derived
  image that compiles native modules lets node-gyp download them or adds them itself.
- The base image stores OpenCode, Claude Code and `oc`/`kubectl` once each
  instead of keeping unused copies, for a much smaller download. OpenCode comes
  from its npm platform package, so the `opencode2` alias is gone (ADR-0071).
- Integration guides lead with `exoshell providers add <id>` and keep the raw
  `openshell provider` commands as the manual equivalent.
- Provider commands share one core in `exoshell.providers` (OpenShell gateway,
  profile definitions, refresh logic and prompting) instead of importing each
  other's helpers.

### Added

- The Atlassian OAuth helper is built into `exoshell providers` (standard library
  only; no curl, jq or openssl). It verifies the OAuth `state` of the redirect,
  stores its state in `~/.local/state/exoshell/oauth/` (`0700` directory, `0600`
  file, never wider) and moves the old `~/.config/openshell` file there.
  `scripts/atlassian-mcp-oauth.sh` is gone: use `providers add|rotate|sync|remove`.
- `exoshell providers remove` deletes instances and revokes OAuth authorization.

- `exoshell providers sync` replaces `providers update` (same diff, widening warning,
  `--check` and `-y`); `providers rotate` accepts instance names and `-y`, lists
  every instance with stored credentials, and no longer has `--all`.

- `exoshell providers add` imports profiles as needed and creates provider
  instances; it replaces `providers setup` and adds `--name` and `-y/--assume-yes`
  (secrets from the environment only). `setup --only-import|--only-create` are gone.

- `exoshell providers` (and `providers status`) shows imported, stale and
  credential-less providers and the command that fixes each; `--all`, `--json`
  and `--check` are available, and `exoshell doctor` reports a summary.

- `exoshell` command line with `agent`, `doctor`, `update`, `uninstall`,
  `image build`, `completion` and `providers` (status), `providers add|rotate|sync|remove` commands.
- Python package with layered data directories, version stamp and bash/zsh
  completion.
- Tag-driven release workflow publishing to PyPI, ghcr and GitHub releases.
