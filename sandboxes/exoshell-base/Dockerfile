# syntax=docker/dockerfile:1

# Generic OpenShell sandbox image: stock nvcr minimal base plus the extra CLIs
# this setup runs. Creates user `sandbox` (home /sandbox).
#
# OpenShell 0.1.12: stock default workload image nvcr.io/nvidia/base/ubuntu
# (replaces retired community base). See ADR-0051.
#
# Build (Podman):  podman build -t exoshell-base .
# OpenShell:       openshell sandbox create --from localhost/exoshell-base:latest ...
# OpenShell 0.1.0 `--from` accepts a built image reference, not a build directory.
#
# Pin ARG versions (agent CLIs and extra tools). Bump and rebuild to upgrade.
# Every direct download is checked against a SHA-256 pinned here (ADR-0074). To bump
# a version and its checksums together, run check_versions.py --set PIN=VERSION from
# .agents/skills/bump-exoshell-base-versions/scripts.
#
# Layers are reproducible (ADR-0072): scripts/build-base-image.sh fixes file
# timestamps, so a step that produces the same files yields the same layer and
# users download only layers that changed. Every step that runs a package manager
# or a CLI therefore mounts tmpfs over the paths that collect logs and caches
# (/root, /tmp, and for apt /var/log, the ldconfig cache and the package lists).
# Never write a timestamp, random ID or cache into any other path.

ARG BASE_IMAGE=nvcr.io/nvidia/base/ubuntu:noble-20261120.1@sha256:83f1b064a50512287718d82b40a56aa22f8bf79d3031aa966cc82ae863bfa01d
ARG UV_VERSION=0.14.0
ARG UV_DIGEST=sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f
ARG GH_VERSION=2.108.0
ARG NODE_VERSION=26.15.1

FROM ghcr.io/astral-sh/uv:${UV_VERSION}@${UV_DIGEST} AS uv-source
FROM ${BASE_IMAGE}

USER root

# BuildKit and Podman populate this from an explicit target platform.
ARG TARGETARCH
ARG GH_VERSION=2.108.0
ARG GH_SHA256_AMD64=76a64c047e63e296c7dc193ec56918dd852b6da8f1dbeeab5e60eb1faed01b7f
ARG GH_SHA256_ARM64=dc79baf37de1cd59e48ea51176ab2e2f86822da14fc1f7aec7a9c5f6792843ac
ARG NODE_VERSION=26.15.1
ARG NODE_SHA256_AMD64=1866b4e5a0116e006cdffd40c32980429760613406df18fa5e8900efd0a662cd
ARG NODE_SHA256_ARM64=445cbe20f8dd106dabd470c81bcb0f7758684dac81dc2b68dffcb8af6de927b5

# Installed by uv, so the pinned uv must know this version.
ARG PYTHON_VERSION=3.14.11
ARG GWS_VERSION=0.22.5
ARG CODEX_VERSION=0.179.0
ARG CLAUDE_VERSION=2.1.352
ARG CLAUDE_SHA256_AMD64=8bc94a846d365351c589c3e249b3c15de0f4fa7b17e32b903ad137d9cfdfa2fa
ARG CLAUDE_SHA256_ARM64=c8cb45c2b0d99c8ff8c8d5c82bee3164a367da500de74635afb656278edf8588
ARG OPENCODE_VERSION=2.6.4
ARG OPENCODE_DOUBLE_CTRL_C_VERSION=0.3.2
ARG GLAB_VERSION=1.140.0
ARG GLAB_SHA256_AMD64=122d79b077a23cebe169e9fc529b2fb94dcb7591babf9dfd6ece0ef32ef12b3c
ARG GLAB_SHA256_ARM64=1ba946e3599f9a32ffde4726c11aa9a24e7640ae80c6933a03e754e5600767b5
ARG OC_VERSION=4.22.26
ARG OC_SHA256_AMD64=17f68cfa20abf80773f1a911afef24436bb994c51fb9dbc6c71fb13a1a5d58f3
ARG OC_SHA256_ARM64=47b82575d652d880bdb9c19fa8d2d5d577a21af63aa2f5f13e95583d63ea5fe8
ARG ORAS_VERSION=1.5.0
ARG ORAS_SHA256_AMD64=a3f9600ede822fa0eacc1160cb27243c1253f62cf2ddada7bebe203c551e6bb6
ARG ORAS_SHA256_ARM64=26a0cc897d9237b828c997b767d096798cdb46184183e20765d623edaf3eba95
ARG YQ_VERSION=4.55.1
ARG YQ_SHA256_AMD64=6e92be74575f4a03255b0aff9f7fcba37071a26c955387d4f62ca21ed4e190e9
ARG YQ_SHA256_ARM64=69d0349df0e6b6bcedc7261d4672c09169505fbbbce277e4a20dcec8ee7580e9
ARG TKN_VERSION=0.47.1
ARG TKN_SHA256_AMD64=0c6eba5fd195831b302a266070fcd819e1bf6ffdbdad2ea58e8ac7624ade5cfc
ARG TKN_SHA256_ARM64=6a68cb28fac546756754d92ebef881e72640256ae3cc6cbcf29d17050e48f046
ARG PRE_COMMIT_VERSION=4.7.0
ARG PYTEST_VERSION=9.2.0
ARG MYPY_VERSION=2.5.0
ARG TYPES_PYYAML_VERSION=6.0.12.20261220
ARG AST_GREP_VERSION=0.51.4

ENV DEBIAN_FRONTEND=noninteractive

# 1. Bootstrap FIRST: apt tools before any network installer.
# Minimal set only: procps already in nvcr (redundant, omitted), gnupg/lsb-release
# dropped (no NodeSource/githubcli apt repos left — steps 3-4 below use immutable
# direct downloads). xz-utils deliberately dropped (retired base had it, new flow
# uses .tar.gz only). Deliberately WITHOUT iproute2/iptables/nftables/net-tools —
# obsolete per v0.1.6 #3967. dnsutils/traceroute only if wanted; default: omit.
# Search and JSON tools (fd, jq, rg) share this layer because
# every apt step rewrites the dpkg status file. Debian names the fd binary fdfind,
# so add the customary fd command. No skopeo: Ubuntu rarely rebuilds it with a
# fixed Go, and oras covers registry reads (ADR-0082). Node 26 needs libatomic1.
# The upgrade brings Ubuntu's fixes for packages of the base image, which otherwise
# wait for a new base (ADR-0082). Phased updates reach only a random part of the
# machines at first, so skip them; security updates are never phased.
# Build toolchain (build-essential/gcc/make), nano/vim-tiny, tzdata deliberately
# dropped (retired base had them, final image installs prebuilt bins only).
RUN --mount=type=tmpfs,target=/var/log --mount=type=tmpfs,target=/var/cache/ldconfig \
    --mount=type=tmpfs,target=/var/lib/apt/lists \
    apt-get update \
    && apt-get upgrade -y -o APT::Get::Never-Include-Phased-Updates=true \
    && apt-get install -y --no-install-recommends \
        ca-certificates \
        curl \
        fd-find \
        git \
        jq \
        libatomic1 \
        openssh-client \
        openssh-sftp-server \
        ripgrep \
    && ln -sfn /usr/bin/fdfind /usr/local/bin/fd

# 2. Users: sandbox ONLY (no supervisor user — supervisor runs outside the
# workload since v0.1.11 driver split). The UID/GID are fixed so a gateway
# `userns = "keep-id:uid=1000,gid=1000"` maps the host user onto `sandbox` at
# runtime (ADR-0070); keep them in step with exoshell.images.SANDBOX_UID/GID.
# Noble's `ubuntu` account, when present, occupies 1000:1000; remove it first.
ARG SANDBOX_UID=1000
ARG SANDBOX_GID=1000
RUN set -eux; \
    existing_user="$(getent passwd "${SANDBOX_UID}" | cut -d: -f1 || true)"; \
    if [ -n "${existing_user}" ]; then userdel -r "${existing_user}" || userdel "${existing_user}"; fi; \
    existing_group="$(getent group "${SANDBOX_GID}" | cut -d: -f1 || true)"; \
    if [ -n "${existing_group}" ]; then groupdel "${existing_group}"; fi; \
    groupadd --gid "${SANDBOX_GID}" sandbox; \
    useradd --uid "${SANDBOX_UID}" --gid "${SANDBOX_GID}" --no-create-home \
        --no-log-init -d /sandbox -s /bin/bash sandbox; \
    install -d -o sandbox -g sandbox /sandbox /workspace
LABEL exoshell.sandbox-uid="${SANDBOX_UID}" \
      exoshell.sandbox-gid="${SANDBOX_GID}"

# 3. Node 26 and its bundled npm via immutable nodejs.org tarball.
# MUST extract to /usr (not /usr/local): policy + providers allow only
# /usr/bin/node and /usr/lib/node_modules/npm/... (policy.yaml:214,
# provider-npm-registry.yaml:28-32). /usr/local would break enforcement and move
# global installs to /usr/local/lib. .tar.gz avoids xz (absent in nvcr).
# C headers are skipped (the image has no compiler), as are the top-level docs.
RUN --mount=type=tmpfs,target=/root --mount=type=tmpfs,target=/tmp \
    set -eux; \
    arch="${TARGETARCH:-$(dpkg --print-architecture)}"; \
    case "$arch" in amd64) node_arch=x64; sha256="${NODE_SHA256_AMD64}" ;; arm64) node_arch=arm64; sha256="${NODE_SHA256_ARM64}" ;; *) echo "unsupported $arch" >&2; exit 1;; esac; \
    tmp=$(mktemp -d); \
    curl -fsSL "https://nodejs.org/dist/v${NODE_VERSION}/node-v${NODE_VERSION}-linux-${node_arch}.tar.gz" -o "$tmp/node.tar.gz"; \
    echo "$sha256  $tmp/node.tar.gz" | sha256sum -c -; \
    root="node-v${NODE_VERSION}-linux-${node_arch}"; \
    tar -xzf "$tmp/node.tar.gz" -C /usr --strip-components=1 \
        --exclude="$root/include" --exclude="$root/CHANGELOG.md" --exclude="$root/README.md"; \
    rm -rf "$tmp"; \
    node --version | grep -F "${NODE_VERSION}"; \
    npm --version

# 4. gh via immutable .deb from cli/cli releases — NEW PIN (retired = 2.93.0).
# Apt repo rejected: it tracks latest only, "gh=2.93.0*" 404s after next release.
# .deb installs to /usr/bin/gh, matching retired (/usr/bin/gh only, no
# /usr/local/bin/gh) and policy/provider (/usr/bin/gh). No new symlink.
RUN --mount=type=tmpfs,target=/root --mount=type=tmpfs,target=/tmp \
    --mount=type=tmpfs,target=/var/log --mount=type=tmpfs,target=/var/cache/ldconfig \
    --mount=type=tmpfs,target=/var/lib/apt/lists \
    set -eux; \
    arch="${TARGETARCH:-$(dpkg --print-architecture)}"; \
    case "$arch" in amd64) deb_arch=amd64; sha256="${GH_SHA256_AMD64}" ;; arm64) deb_arch=arm64; sha256="${GH_SHA256_ARM64}" ;; *) echo "unsupported $arch" >&2; exit 1;; esac; \
    tmp=$(mktemp -d); \
    curl -fsSL "https://github.com/cli/cli/releases/download/v${GH_VERSION}/gh_${GH_VERSION}_linux_${deb_arch}.deb" -o "$tmp/gh.deb"; \
    echo "$sha256  $tmp/gh.deb" | sha256sum -c -; \
    apt-get update && apt-get install -y --no-install-recommends "$tmp/gh.deb"; \
    gh --version | grep -F "${GH_VERSION}"

# 5. uv + Python + seeded venv + shell init + skills skeleton
# (replaces what community base provided: /sandbox/.venv, .bashrc/.profile,
# UV_PYTHON_INSTALL_DIR, /sandbox/.agents/skills, /sandbox/.claude/skills).
# --system skips the venv, so the python links keep working if a user deletes it.
# Set the mode here: a later chmod can store a second copy of uv in its layer.
COPY --chmod=0755 --from=uv-source /uv /uvx /usr/local/bin/
ENV UV_PYTHON_INSTALL_DIR=/sandbox/.uv/python \
    VIRTUAL_ENV=/sandbox/.venv \
    PATH="/sandbox/.venv/bin:/usr/local/bin:/usr/bin:/bin"
RUN --mount=type=tmpfs,target=/root --mount=type=tmpfs,target=/tmp \
    set -eux; \
    uv python install "${PYTHON_VERSION}"; \
    uv venv --seed /sandbox/.venv; \
    UV_PYTHON="$(uv python find --system --managed-python "${PYTHON_VERSION}")"; \
    ln -sfn "$UV_PYTHON" /usr/local/bin/python3; \
    ln -sfn "$UV_PYTHON" /usr/local/bin/python; \
    chown -R sandbox:sandbox /sandbox/.venv /sandbox/.uv; \
    printf '%s\n' 'export PATH="/sandbox/.venv/bin:/usr/local/bin:/usr/bin:/bin"' 'export VIRTUAL_ENV="/sandbox/.venv"' 'export UV_PYTHON_INSTALL_DIR="/sandbox/.uv/python"' 'export PS1="\u@\h:\w\$ "' > /sandbox/.bashrc; \
    printf '%s\n' '[ -f ~/.bashrc ] && . ~/.bashrc' > /sandbox/.profile; \
    chown sandbox:sandbox /sandbox/.bashrc /sandbox/.profile; \
    install -d -o sandbox -g sandbox /sandbox/.agents/skills /sandbox/.claude/skills

# ast-grep provides structural code search and rewriting. Its `sg` alias
# conflicts with the system's /usr/bin/sg, so install under a separate prefix
# and expose only the unambiguous command on PATH.
RUN --mount=type=tmpfs,target=/root --mount=type=tmpfs,target=/tmp \
    npm install -g --prefix /opt/ast-grep "@ast-grep/cli@${AST_GREP_VERSION}" \
    && ln -s /opt/ast-grep/bin/ast-grep /usr/local/bin/ast-grep \
    && ast-grep --version | grep -F "${AST_GREP_VERSION}"

# gws must stay at the policy path /usr/local/bin/gws +
# /usr/local/lib/node_modules/@googleworkspace/** (policy.yaml:215-216,
# provider-gws-cli.yaml:58-60): install with an explicit /usr/local prefix even
# though node/npm themselves live in /usr (prefix /usr would land gws in
# /usr/bin + /usr/lib, which policy does not allow).
RUN --mount=type=tmpfs,target=/root --mount=type=tmpfs,target=/tmp \
    npm install -g --prefix /usr/local "@googleworkspace/cli@${GWS_VERSION}"

# Overlay newer Codex on the retired community-`base` npm layout (/usr/bin + /usr/lib).
# The `exoshell-codex-cli` profile allows /usr/bin/codex, /usr/local/bin/codex, and
# /usr/lib/node_modules/@openai/** (resolved exe path, not the PATH shim).
RUN --mount=type=tmpfs,target=/root --mount=type=tmpfs,target=/tmp \
    npm install -g "@openai/codex@${CODEX_VERSION}"

# OpenCode v2: install only the platform package, not the @opencode/cli wrapper.
# The wrapper's optional dependencies make npm download four ~270 MB builds
# (glibc, musl and two baseline variants) and run one of them (ADR-0071). This
# is the glibc build, which needs AVX2 on x64. Policy matches the resolved ELF
# through /usr/lib/node_modules/@opencode/**; the links are the PATH shims.
RUN --mount=type=tmpfs,target=/root --mount=type=tmpfs,target=/tmp \
    set -eux; \
    arch="${TARGETARCH:-$(dpkg --print-architecture)}"; \
    case "$arch" in amd64) npm_arch=x64 ;; arm64) npm_arch=arm64 ;; *) echo "unsupported $arch" >&2; exit 1;; esac; \
    npm install -g "@opencode/cli-linux-${npm_arch}@${OPENCODE_VERSION}"; \
    ln -sfn "/usr/lib/node_modules/@opencode/cli-linux-${npm_arch}/bin/opencode" /usr/bin/opencode; \
    ln -sfn /usr/bin/opencode /usr/local/bin/opencode; \
    opencode --version | grep -F "${OPENCODE_VERSION}"

# Claude Code: the native binary that Anthropic's installer would fetch, downloaded
# directly so that its checksum is pinned here and no install script runs (ADR-0082).
# npm is deprecated and would land under /usr/lib/node_modules/@anthropic-ai/**,
# which profiles omit.
RUN --mount=type=tmpfs,target=/root --mount=type=tmpfs,target=/tmp \
    set -eux; \
    arch="${TARGETARCH:-$(dpkg --print-architecture)}"; \
    case "$arch" in amd64) claude_arch=x64; sha256="${CLAUDE_SHA256_AMD64}" ;; arm64) claude_arch=arm64; sha256="${CLAUDE_SHA256_ARM64}" ;; *) echo "unsupported $arch" >&2; exit 1;; esac; \
    curl -fsSL "https://storage.googleapis.com/claude-code-dist-86c565f3-f756-42ad-8dfa-d59b1c096819/claude-code-releases/${CLAUDE_VERSION}/linux-${claude_arch}/claude" -o /tmp/claude; \
    echo "$sha256  /tmp/claude" | sha256sum -c -; \
    install -m 0755 /tmp/claude /usr/local/bin/claude; \
    ln -sfn /usr/local/bin/claude /usr/bin/claude; \
    /usr/local/bin/claude --version | grep -F "${CLAUDE_VERSION}"

# Keep the Claude pin at runtime (writable home would otherwise auto-update).
ENV DISABLE_AUTOUPDATER=1 \
    DISABLE_UPDATES=1

# glab, oc+kubectl, oras, yq, tkn (+ kubectl-tkn plugin). Plain Podman builds
# do not inject TARGETARCH, so use the native Debian architecture in that case.
# oc and kubectl are one multi-call binary; a hard link stores it once and keeps
# /usr/bin/kubectl a real path for policy matching. cmp fails if they diverge.
RUN --mount=type=tmpfs,target=/root --mount=type=tmpfs,target=/tmp \
    set -eux; \
    arch="${TARGETARCH:-$(dpkg --print-architecture)}"; \
    case "$arch" in \
      amd64) goarch=amd64; xarch=x86_64; oc_dir=x86_64; \
        glab_sha256="${GLAB_SHA256_AMD64}"; oc_sha256="${OC_SHA256_AMD64}"; \
        oras_sha256="${ORAS_SHA256_AMD64}"; yq_sha256="${YQ_SHA256_AMD64}"; \
        tkn_sha256="${TKN_SHA256_AMD64}" ;; \
      arm64) goarch=arm64; xarch=aarch64; oc_dir=aarch64; \
        glab_sha256="${GLAB_SHA256_ARM64}"; oc_sha256="${OC_SHA256_ARM64}"; \
        oras_sha256="${ORAS_SHA256_ARM64}"; yq_sha256="${YQ_SHA256_ARM64}"; \
        tkn_sha256="${TKN_SHA256_ARM64}" ;; \
      *) echo "unsupported TARGETARCH=$arch" >&2; exit 1 ;; \
    esac; \
    tmp=$(mktemp -d); \
    curl -fsSL "https://gitlab.com/gitlab-org/cli/-/releases/v${GLAB_VERSION}/downloads/glab_${GLAB_VERSION}_linux_${goarch}.tar.gz" \
      -o "$tmp/glab.tar.gz"; \
    echo "$glab_sha256  $tmp/glab.tar.gz" | sha256sum -c -; \
    tar -xzf "$tmp/glab.tar.gz" -C "$tmp"; \
    install -m 0755 "$tmp/bin/glab" /usr/bin/glab; \
    curl -fsSL "https://mirror.openshift.com/pub/openshift-v4/${oc_dir}/clients/ocp/${OC_VERSION}/openshift-client-linux.tar.gz" \
      -o "$tmp/oc.tar.gz"; \
    echo "$oc_sha256  $tmp/oc.tar.gz" | sha256sum -c -; \
    tar -xzf "$tmp/oc.tar.gz" -C "$tmp" oc kubectl; \
    cmp "$tmp/oc" "$tmp/kubectl"; \
    install -m 0755 "$tmp/oc" /usr/bin/oc; \
    ln -f /usr/bin/oc /usr/bin/kubectl; \
    ln -sfn /usr/bin/kubectl /usr/local/bin/kubectl; \
    curl -fsSL "https://github.com/oras-project/oras/releases/download/v${ORAS_VERSION}/oras_${ORAS_VERSION}_linux_${goarch}.tar.gz" \
      -o "$tmp/oras.tar.gz"; \
    echo "$oras_sha256  $tmp/oras.tar.gz" | sha256sum -c -; \
    tar -xzf "$tmp/oras.tar.gz" -C "$tmp" oras; \
    install -m 0755 "$tmp/oras" /usr/local/bin/oras; \
    ln -sfn /usr/local/bin/oras /usr/bin/oras; \
    curl -fsSL "https://github.com/mikefarah/yq/releases/download/v${YQ_VERSION}/yq_linux_${goarch}" \
      -o "$tmp/yq"; \
    echo "$yq_sha256  $tmp/yq" | sha256sum -c -; \
    install -m 0755 "$tmp/yq" /usr/bin/yq; \
    curl -fsSL "https://github.com/tektoncd/cli/releases/download/v${TKN_VERSION}/tkn_${TKN_VERSION}_Linux_${xarch}.tar.gz" \
      -o "$tmp/tkn.tar.gz"; \
    echo "$tkn_sha256  $tmp/tkn.tar.gz" | sha256sum -c -; \
    tar -xzf "$tmp/tkn.tar.gz" -C "$tmp" tkn; \
    install -m 0755 "$tmp/tkn" /usr/local/bin/tkn; \
    ln -sfn /usr/local/bin/tkn /usr/bin/tkn; \
    ln -sfn /usr/local/bin/tkn /usr/local/bin/kubectl-tkn; \
    ln -sfn /usr/local/bin/tkn /usr/bin/kubectl-tkn; \
    rm -rf "$tmp"

# pre-commit, pytest and mypy into the image-wide venv (on PATH as /sandbox/.venv/bin)
# so agents can run repository hooks, tests and type checks without PyPI access.
# RUN as root, so restore sandbox ownership afterwards, touching only new files:
# a blanket chown can copy unchanged files into this layer.
RUN --mount=type=tmpfs,target=/root --mount=type=tmpfs,target=/tmp \
    uv pip install --python /sandbox/.venv/bin/python \
        "pre-commit==${PRE_COMMIT_VERSION}" "pytest==${PYTEST_VERSION}" \
        "mypy==${MYPY_VERSION}" "types-PyYAML==${TYPES_PYYAML_VERSION}" \
    && ln -sfn /sandbox/.venv/bin/pre-commit /usr/local/bin/pre-commit \
    && ln -sfn /sandbox/.venv/bin/pre-commit /usr/bin/pre-commit \
    && ln -sfn /sandbox/.venv/bin/pytest /usr/local/bin/pytest \
    && ln -sfn /sandbox/.venv/bin/pytest /usr/bin/pytest \
    && ln -sfn /sandbox/.venv/bin/mypy /usr/local/bin/mypy \
    && ln -sfn /sandbox/.venv/bin/mypy /usr/bin/mypy \
    && find /sandbox/.venv ! -user sandbox -exec chown -h sandbox:sandbox {} +

# Install the upstream skill from this exact pinned glab binary. The companion
# skills document ExOShell's provider and policy behavior without forking it.
# RUN as root, so restore sandbox ownership afterwards. glab also writes a config
# file with the current time, which goes to the discarded /tmp.
RUN --mount=type=tmpfs,target=/root --mount=type=tmpfs,target=/tmp \
    HOME=/sandbox GLAB_CONFIG_DIR=/tmp/glab /usr/bin/glab skills install glab --global \
    && chown -R sandbox:sandbox /sandbox/.agents /sandbox/.claude

# Policy-path aliases: Landlock matches these exact paths, not $PATH lookups.
RUN ln -sfn /usr/local/bin/uv /usr/bin/uv \
    && ln -sfn /usr/local/bin/uvx /usr/bin/uvx \
    && ln -sfn /usr/local/bin/python3 /usr/bin/python3

# nvcr base is minimal: §user layer above already created `sandbox` (/sandbox).
# A thin local derivative changes only this account's numeric UID/GID to match
# the owner of the host share. OpenShell still uses /sandbox as the Podman
# workspace; create only the paths that must be writable without rewriting
# ownership metadata for the inherited home directory.
RUN install -d -o sandbox -g sandbox \
        /sandbox/.kube /sandbox/.codex /sandbox/.claude \
        /sandbox/.agents/skills /sandbox/.config/opencode \
        /sandbox/.cache/opencode /sandbox/.local/share/opencode /workspace
# Fresh empty skill dirs from the uv/python layer: collapse to the shared link.
# mkdir guard keeps this idempotent if the dirs already exist.
RUN mkdir -p /sandbox/.claude/skills \
    && find /sandbox/.claude/skills -mindepth 1 -maxdepth 1 -type l -delete \
    && rmdir /sandbox/.claude/skills \
    && ln -s ../.agents/skills /sandbox/.claude/skills

ENV GLAB_CONFIG_DIR=/etc/glab-cli \
    GLAB_CHECK_UPDATE=false

# Local configuration is intentionally last: changing it must not invalidate
# cached package installs or downloaded CLI binaries.
# Codex's SQLite migrations need a writable temp directory. SQLite checks
# /var/tmp first, but the sandbox policy allows /tmp instead.
ENV SQLITE_TMPDIR=/tmp
# Create the parents first: newer BuildKit (seen in v0.35.1) gives directories that
# a COPY creates its --chmod value, and `sandbox` cannot enter a 0644 directory.
RUN install -d -m 0755 /etc/codex /etc/exoshell /etc/exoshell/instructions /usr/local/lib/exoshell
# System-level Codex defaults are independent of disposable user state.
COPY --chmod=0644 codex.config.toml /etc/codex/config.toml
COPY --chmod=0644 agent-instructions/ /etc/exoshell/instructions/
COPY --chmod=0644 render-agent-instructions.py /usr/local/lib/exoshell/render-agent-instructions.py
# -B: bytecode files embed timestamps.
RUN python3 -B /usr/local/lib/exoshell/render-agent-instructions.py
COPY --chmod=0755 exoshell-agent /usr/local/bin/exoshell-agent
# Global defaults keep the image-pinned OpenCode version from updating while
# allowing project configuration to override them.
COPY --chown=sandbox:sandbox --chmod=0644 opencode.json /sandbox/.config/opencode/opencode.json
COPY --chown=sandbox:sandbox --chmod=0644 cli.json /sandbox/.config/opencode/cli.json
# OpenCode TUI safety: first Ctrl+C never quits (stashes text, interrupts a
# running turn, double-press to exit). Vendored as a global discovery plugin
# so the TUI loads it locally with no registry lookup at startup: a bare
# "plugins" npm spec in cli.json re-resolves hundreds of registry packages
# and stalls on "Loading plugins…". Upstream defaults apply (no config entry
# needed; ~/.config/opencode/plugins/ is auto-discovered).
RUN --mount=type=tmpfs,target=/root --mount=type=tmpfs,target=/tmp \
    set -eux; \
    tmp=$(mktemp -d); \
    npm pack "opencode-v2-double-ctrl-c@${OPENCODE_DOUBLE_CTRL_C_VERSION}" --pack-destination "$tmp" >/dev/null; \
    rm -rf /sandbox/.config/opencode/plugins/opencode-v2-double-ctrl-c; \
    mkdir -p /sandbox/.config/opencode/plugins/opencode-v2-double-ctrl-c; \
    tar -xzf "$tmp"/opencode-v2-double-ctrl-c-*.tgz -C /sandbox/.config/opencode/plugins/opencode-v2-double-ctrl-c --strip-components=1; \
    rm -rf "$tmp"; \
    chown -R sandbox:sandbox /sandbox/.config/opencode/plugins; \
    test -f /sandbox/.config/opencode/plugins/opencode-v2-double-ctrl-c/package.json; \
    node -p "require('/sandbox/.config/opencode/plugins/opencode-v2-double-ctrl-c/package.json').version" | grep -F "${OPENCODE_DOUBLE_CTRL_C_VERSION}"
# Keep Claude's mutable user configuration within the writable agent directory.
# Atlassian is registered by exoshell-agent only with a provider credential.
ENV CLAUDE_CONFIG_DIR=/sandbox/.claude
COPY --chmod=0644 claude.config.json /etc/exoshell/claude-atlassian.json
# Register the public GitLab host without storing credentials. glab requires
# config.yml to be exactly 0600, so it must be readable by the sandbox user.
# The root-owned directory prevents glab from atomically replacing this
# image-provided template; provider placeholders remain the only credentials.
COPY --chown=sandbox:sandbox skills/ /sandbox/.agents/skills/
COPY --chown=sandbox:sandbox glab-config.yml /etc/glab-cli/config.yml
RUN chmod 0600 /etc/glab-cli/config.yml

# Several layers above create home subdirectories as root: `install -d`
# intermediates, the build-time glab install under ~/.config, and COPY
# parents. Own the whole trees so the sandbox user can create new XDG
# directories (e.g. ~/.local/state, ~/.config/gh) in this image itself.
RUN chown -R sandbox:sandbox /sandbox/.config /sandbox/.local /sandbox/.cache \
    && chown -h sandbox:sandbox /sandbox/.claude/skills

WORKDIR /sandbox
USER sandbox

# OpenShell replaces ENTRYPOINT/CMD with the supervisor. Pass the agent after `--`.
ENTRYPOINT ["/bin/bash"]
