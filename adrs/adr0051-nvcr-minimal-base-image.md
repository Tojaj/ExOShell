---
status: accepted
date: 2026-12-13
topics:
  - sandbox-image
---

# 51. Base exoshell-base on stock nvcr minimal image

> Amended by [ADR-0070](adr0070-runtime-uid-remap-with-parameterized-keep-id.md)
> (fixed `sandbox` UID, no local image layer),
> [ADR-0071](adr0071-opencode-platform-package.md) (OpenCode package),
> [ADR-0074](adr0074-pin-download-checksums.md) (pinned checksums) and
> [ADR-0076](adr0076-drop-pre-release-compatibility.md) (no image markers). The base
> image is now pinned by digest.

> Amended by [ADR-0082](adr0082-verifiable-base-image.md): the image no longer includes
> `skopeo`. The Python version is now an `ARG` pin.

> Node is now 26, the newest LTS line, supported until April 2029. Its bundled npm
> replaces the separately installed one, and it needs the `libatomic1` package.

## Context

The primary driver is upstream retirement. `NVIDIA/OpenShell-Community`
is retired and archived with this notice:

> OpenShell Community (retired) — This repository is retired and will be
> archived. Its sandbox images, policies, provider profiles, and other
> artifacts are no longer maintained or supported. Existing files remain
> available as historical examples, but you should not depend on this
> repository or its published images for new deployments.
>
> OpenShell no longer depends on the community image catalog. A default
> installation uses the stock `nvcr.io/nvidia/base/ubuntu:24.04` workload
> image, which provides a minimal Ubuntu environment and does not bundle
> agent CLIs or an image-specific policy. Bare catalog names such as
> `base`, `ollama`, and `pi` are no longer expanded by
> `openshell sandbox create --from`.

Until this change, `sandboxes/exoshell-base/Dockerfile` extended the frozen
community base (`ghcr.io/nvidia/openshell-community/sandboxes/base:latest`,
digest `sha256:aeef1c63f00e2913ea002ccb3aaf925f338b5c5d70e63576f0d95c16a138044e`,
last build 2026-05-29). That base is still pullable but receives no updates.
Upstream confirms the new default in
`crates/openshell-core/src/image.rs:10`
(`DEFAULT_SANDBOX_BASE_IMAGE = "nvcr.io/nvidia/base/ubuntu:24.04"`) and
`docs/how-it-works/sandboxes/overview.mdx:248-254`. This record closes the
base investigation left open in [ADR-0050](adr0050-target-openshell-0-1-12.md)
§97–100.

Verified `nvcr` contents (live `skopeo inspect` + `skopeo copy` + layer
extraction, 2026-12-13): 2 layers, ~34 MB compressed, no `USER`/`WORKDIR`,
`Env: PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin +
DEBIAN_FRONTEND=noninteractive`, `Cmd: /bin/bash`, labels confirming
`version 24.04`, `upstream_tag noble-20261120.1`, build date 2026-12-07.
Present: `apt`, `dpkg`, `tar`, `gzip`, `procps` (`/usr/bin/ps`, `pgrep`),
`/usr/sbin/useradd`, `passwd`, `/bin/bash`. Absent: `ca-certificates`,
`curl`, `git`, `gnupg`-managed repos, `openssh-client`,
`openssh-sftp-server`, `node`, `gh`, `python3`, `/sandbox`
(`id sandbox` fails, as expected — the Dockerfile creates it).

Retired community `base` forensics (extracted 2026-12-13): 13 layers,
235 `dpkg` packages versus `nvcr` 92 (retired-only: 143). It provided
`/usr/bin/gh` + `/usr/bin/git` only (no `/usr/local/bin/gh|git`),
`/usr/bin/node` via NodeSource (124 MB, `nodejs -> /etc/alternatives`),
`/usr/bin/ssh` + `/usr/lib/openssh/sftp-server` (no `sshd`), `xz`, and
system `python3.12` plus uv-managed Python 3.14.3. Even the retired image
lacked `sudo`, `vim`, `less`, `unzip`, and `lsb_release` — nothing to
preserve there.

Options considered:

- **Stay on the archived community base.** Rejected: retired, unmaintained,
  and explicitly not for new deployments per the archive notice.
- **Ubuntu-stock `gh`/`nodejs` from Noble `universe`.** Rejected with
  numbers: Noble ships `gh 2.45.0-1build1` / updates `2.45.0-1ubuntu0.3`
  (need `2.107.0`) and `nodejs 18.19.1+dfsg-6ubuntu5` (EOL 2025-04-30,
  need `22.22.1`). PyPI has no official `gh` (`pip install gh` pulls an
  unrelated package and is forbidden); `snap`/`brew`/`conda`/`nvm` are
  unsuitable for a minimal image.
- **Own `fedora-minimal:45` base.** Rejected with numbers: 59 MB, no
  tar/gzip, tag `43` already gone, zero upstream precedent.
- **Stock `nvcr` minimal base plus rebuilt agent/tool layers.** Chosen:
  follows the upstream default, keeps the two-layer flow
  (`exoshell-base` → `local-user/build.sh` → `exoshell-local`) unchanged,
  and reuses immutable direct downloads instead of version-floating apt
  repos.

## Decision

We will base `sandboxes/exoshell-base/Dockerfile` on the stock minimal
image:

```dockerfile
ARG BASE_IMAGE=nvcr.io/nvidia/base/ubuntu:noble-20261120.1
```

We chose the readable date tag now and will digest-pin
`BASE_IMAGE@sha256:83f1b064a50512287718d82b40a56aa22f8bf79d3031aa966cc82ae863bfa01d`
after the first green build; we will never float `24.04` or `:latest`.

We will rebuild the missing layers the retired base used to provide, in
this order:

- Bootstrap `apt` first with the minimal set only: `ca-certificates`,
  `curl`, `git`, `openssh-client`, `openssh-sftp-server`. We dropped
  `gnupg`/`lsb-release` (no NodeSource/GitHub-cli apt repos remain),
  `xz-utils` (new flow uses `.tar.gz` only), `iproute2`/`iptables`/
  `nftables`/`net-tools` (obsolete per v0.1.6 #3967), and build
  toolchain/editors/`tzdata` (final image installs prebuilt binaries
  only). `procps` is already in `nvcr` and is not reinstalled.
- Create the `sandbox` user only (`groupadd -r sandbox`, home
  `/sandbox`, plus `/sandbox` and `/workspace`). There is no supervisor
  user: the supervisor runs outside the workload since the v0.1.11
  driver split.
- Install Node 22 + npm 11 via the immutable `nodejs.org` tarball
  extracted to `/usr` (not `/usr/local`, not NodeSource, not Ubuntu
  `universe`). `/usr` is mandatory: the sandbox policy and npm-registry
  provider allow only `/usr/bin/node` and
  `/usr/lib/node_modules/npm/...`; `/usr/local` would move global
  installs to `/usr/local/lib` and break enforcement. The `.tar.gz`
  avoids `xz`. `TARGETARCH` with a `dpkg --print-architecture` fallback
  covers amd64 and arm64.
- Install `gh` via the immutable `.deb` from `cli/cli` releases to
  `/usr/bin/gh`, preserving the retired `/usr/bin`-only layout (no new
  symlink) and the policy/provider `/usr/bin/gh` match. The `githubcli`
  apt repo is rejected because it tracks latest only
  (`gh=2.93.0*` 404s after the next release).
- Provide `uv` + Python 3.14.3 + seeded `/sandbox/.venv` + shell init +
  skills skeleton via the `uv-source` stage, replacing what community
  `base` provided: `UV_PYTHON_INSTALL_DIR`, `VIRTUAL_ENV`, `PATH`
  (`/sandbox/.venv/bin:/usr/local/bin:/usr/bin:/bin`), verbatim
  `.bashrc`/`.profile`, and `/sandbox/.agents/skills` +
  `/sandbox/.claude/skills`. `python` links match the retired layout
  (`/usr/local/bin/python*` directly to the uv interpreter); `PATH`
  deliberately omits `/usr/sbin` as before (`local-user` uses absolute
  `/usr/sbin/*` paths).

We will keep the existing tool layers with ordering fixes: `fd-find`/`jq`/
`ripgrep`/`skopeo` plus the `fd` symlink; `npm install -g` overlays
(ast-grep, `gws` with explicit `--prefix /usr/local` to stay on the
policy path, Codex on the retired `/usr/bin` + `/usr/lib` npm layout,
OpenCode v2 with the `opencode-ai` removal guard); the Claude native
`install.sh` layer still before `DISABLE_*`; the glab/oc/oras/yq/tkn
tarball layer (`tar`/`gzip`/`dpkg` already verified present); `uv pip
install pre-commit` and `glab skills install` each followed by restoring
`sandbox` ownership (both run as root); the early `COPY --from=uv-source`
moved before the tool layers while the `chmod 0755 uv/uvx` plus
`/usr/bin` symlinks and `/usr/bin/python3` policy-alias layer stays;
the `mkdir -p /sandbox/.claude/skills` guard before the
skills-collapse `find -delete && rmdir && ln -s` lines so it works on
fresh empty dirs. All `COPY` config lines, `ENV`, markers
(`skills-import-v1`, `instructions-import-v1`), `WORKDIR /sandbox`,
`USER sandbox`, and `ENTRYPOINT ["/bin/bash"]` stay unchanged.

Implemented pins at migration time (Option C per
[ADR-0011](adr0011-pin-sandbox-cli-versions.md), which stays normative
for the new `.deb` + tarball artifacts): `UV 0.13.15`, `GH 2.107.0`,
`NODE 22.22.1` (+ `npm 11.11.0`), `GWS 0.22.5`, `CODEX 0.177.4`,
`CLAUDE 2.1.332`, `OPENCODE 2.5.1`,
`OPENCODE_DOUBLE_CTRL_C 0.3.2`, `GLAB 1.138.0`, `OC 4.15.59`,
`ORAS 1.4.0`, `YQ 4.55.1`, `TKN 0.47.1`, `PRE_COMMIT 4.7.0`,
`AST_GREP 0.51.4`, Python `3.14.3`.

No launcher, `policies/policy.yaml`, provider-profile, or `local-user`
logic changes were needed: the `/usr/bin/node` +
`/usr/lib/node_modules/**` and `/usr/bin/gh` layouts are preserved.
`provider-github-cli.yaml` and `my-policies/*.yaml` `gh` paths are
verify-only.

## Consequences

### Positive

- The image follows the supported upstream default instead of an
  archived, unmaintained base.
- Policy and provider `binaries:` paths keep matching without churn
  (`/usr/bin/node`, `/usr/lib/node_modules/**`, `/usr/bin/gh`,
  `/usr/local/bin/gws` + `/usr/local/lib/node_modules/@googleworkspace/**`).
- Every CLI remains pinned in `Dockerfile` `ARG`s with immutable
  artifact sources (date-tagged base, `.deb`, tarballs); the
  `bump-exoshell-base-versions` checker stays the single version source.
- Minimal bootstrap shrinks the apt surface (no repo-management or
  toolchain packages) while keeping reproducible prebuilt-binary
  installs.

### Negative / constraints

- The image owns the bootstrap burden the retired base used to carry:
  base date-tag/digest and CLI bumps require rebuilds and version
  review.
- The date tag must still be digest-pinned after the first green build
  (plan acceptance §5.5); docs record the final digest only after the
  pin, not before.
- The `local-user` Noble-`ubuntu` comment is stale after migration
  (comment-only refresh; logic is a safe no-op without an `ubuntu`
  user).
- Rollback until green: keep the last community-based image tag
  locally; fallback is
  `BASE_IMAGE=ghcr.io/nvidia/openshell-community/sandboxes/base@sha256:aeef1c63f00e2913ea002ccb3aaf925f338b5c5d70e63576f0d95c16a138044e`.

## References

- [`sandboxes/exoshell-base/Dockerfile`](../sandboxes/exoshell-base/Dockerfile) — implemented `nvcr` base
- [ADR-0050](adr0050-target-openshell-0-1-12.md) — investigation note (§97–100) closed by this record
- [ADR-0011](adr0011-pin-sandbox-cli-versions.md) — Option C pinning, normative for `.deb` + tarball artifacts
- [ADR-0005](adr0005-custom-sandbox-image.md) / [ADR-0014](adr0014-portable-launcher-and-image-identity.md) — custom layered image lineage
- [`policies/policy.yaml`](../policies/policy.yaml) — `/usr/bin/node`, `/usr/local/bin/gws`, `/usr/bin/gh` paths preserved
- [`provider-profiles/provider-github-cli.yaml`](../provider-profiles/provider-github-cli.yaml), [`provider-profiles/provider-npm-registry.yaml`](../provider-profiles/provider-npm-registry.yaml), [`provider-profiles/provider-gws-cli.yaml`](../provider-profiles/provider-gws-cli.yaml) — verify-only, no change
- Upstream: [OpenShell-Community (retired)](https://github.com/NVIDIA/OpenShell-Community), [`image.rs:10` default base](https://github.com/ai-openshell/openshell), [v0.1.12 sandboxes](https://docs.nvidia.com/openshell/v0.1.12/how-it-works/sandboxes/runtimes.md)
