# Generic OpenShell sandbox image

This image extends the stock minimal Ubuntu image that OpenShell uses by default
(`nvcr.io/nvidia/base/ubuntu`, pinned by digest; see
[ADR-0051](../../adrs/adr0051-nvcr-minimal-base-image.md)) with the command-line
tools and non-secret agent defaults used by this repository. It sets up this
container identity:

| Setting | Value |
|---|---|
| User/group | `sandbox` |
| Home | `/sandbox` |
| Shared workspace mount | `/workspace` |
| OpenShell OCI workdir | `/sandbox` |
| Agent runtime state | Selected-agent tmpfs below `/sandbox` |

`/sandbox` remains the workdir because OpenShell manages that workspace. The
image includes `/usr/local/bin/exoshell-agent` to start a command in a selected
project below `/workspace`:

```text
exoshell-agent PROJECT -- COMMAND [ARG ...]
```

`PROJECT` must be an existing absolute directory whose resolved path stays
under `/workspace`. The helper changes into it and replaces itself with
`COMMAND`, passing arguments and exit status unchanged. OpenShell's sandbox
create command does not select the main process's workdir, so the launcher
passes the translated project path explicitly. Direct `openshell sandbox
create` users can pass the same invocation after `--`, with a writable host
share mounted at `/workspace`.

For example, from this repository, replace the image, host path, and provider
name with values configured on your gateway:

```bash
openshell sandbox create \
  --from ghcr.io/tojaj/exoshell-base:main \
  --provider AGENT_PROVIDER \
  --policy ./policies/policy.yaml \
  --driver-config-json='{"podman":{"mounts":[{"type":"bind","source":"/absolute/path/to/share","target":"/workspace","read_only":false,"selinux_label":"shared"}]}}' \
  -- /usr/local/bin/exoshell-agent /workspace -- codex
```

To initialize GWS, attach a provider that
supplies non-empty `GWS_CLIENT_ID`, `GWS_CLIENT_SECRET`, and
`GWS_REFRESH_TOKEN`, and mount a tmpfs at `/tmp/gws`. The helper writes
`/tmp/gws/credentials.json` as a private `authorized_user` JSON file. It creates
`/tmp/gws/config` as a private directory for the GWS token and discovery caches,
then sets the GWS CLI path variables for the command. When none of the three
values are non-empty, it skips initialization; a partial set fails startup.
For a direct OpenShell GWS launch, add its provider and add
`{"type":"tmpfs","target":"/tmp/gws","mode":511}` to the same Podman
`mounts` array (`511` is the decimal value of mode `0777`).
The ExOShell launcher supplies this mount unconditionally, including for
providers attached after creation. After provider changes, wait for application
and invoke the helper through a fresh exec or SSH environment; an existing shell
keeps its original environment. Bare agent commands bypass initialization.
The tmpfs mount supplies the writable directory and keeps its credentials file
and GWS cache out of the container's writable layer. It is not required for
GWS itself: an image-created writable `/tmp/gws` would also work. With that
alternative, those files remain in a sandbox retained with `--keep` until it
is deleted; the normal `--no-keep` lifecycle deletes the container layer.

## Build

```bash
podman build -t exoshell-base sandboxes/exoshell-base
```

To skip the build, pull the image that CI publishes (`exoshell image pull` picks
the tag matching your ExOShell version):

```bash
podman pull ghcr.io/tojaj/exoshell-base:main
```

The `main` tag follows the `main` branch. CI rebuilds it when the image changes and once
a day for current apt packages (ADR-0075). An image built for a commit is also tagged
`sha-<first 12 commit characters>`. Before it pushes, CI runs the tests that use the
image's agent CLIs and startup scripts inside the image. Images are `linux/amd64` only.

CI builds with `scripts/build-base-image.sh`, which makes layers reproducible, so
a pull downloads only the layers that changed (ADR-0072). When you add a build
step, keep logs, caches and timestamps out of its layer as the `Dockerfile` header
describes. The workflow summary lists the layers that differ from the `main` image.

The image creates `sandbox` with a fixed UID and GID, `1000:1000`, recorded in
the `exoshell.sandbox-uid` and `exoshell.sandbox-gid` labels. A gateway with
`userns = "keep-id:uid=1000,gid=1000"` maps the host user onto that account at
runtime (ADR-0070); CI checks the IDs with `scripts/check-image-identity.py`.
No local layer is needed for writable rootless-Podman bind mounts.

The image includes these command-line tools:

- `codex` — OpenAI coding agent.
- `claude` — Claude Code coding agent.
- `opencode` — OpenCode coding agent.
- `gws` — Google Workspace CLI for Docs, Drive, and other Workspace services.
- `glab` — GitLab CLI for repositories, merge requests, and CI.
- `oc`, `kubectl` — OpenShift and Kubernetes cluster CLIs.
- `uv`, `uvx` — Python package and tool runners.
- `rg` — fast text search across files.
- `fd` — fast file and directory search.
- `ast-grep` — structural code search and rewriting.
- `jq` — JSON querying and transformation.
- `pre-commit` — run repository commit hooks.
- `pytest` — run repository test suites.
- `oras` — work with OCI registry artifacts.
- `skopeo` — inspect remote container images and copy them to local storage
  without a container daemon.
- `yq` — query and edit YAML files.
- `tkn` — inspect and run Tekton pipelines and tasks.

Package installation and downloads require an attached
[package registry provider](../../docs/integrations/registries.md#opt-in-package-registries).
In particular, `uvx` cannot fetch Python MCP dependencies from PyPI without
the `exoshell-pypi-packages-ro` provider. Go and Cargo are not installed in this image.
Public image inspection and downloads with `skopeo` or `oras` require the
matching `exoshell-ghcr-registry-ro`, `exoshell-dockerhub-registry-ro`, or `exoshell-quay-registry-ro` provider.
Skopeo uses the distribution package version. Rebuild the base and derived
image layers to add it to existing installations.

Pinned tool version build arguments live in `Dockerfile`. Non-secret Codex
defaults are copied to `/etc/codex/config.toml`; OpenCode automatic updates are
disabled by global `/sandbox/.config/opencode/opencode.json` configuration
(`"update": "disable"`).
Projects can override those OpenCode defaults with their own `opencode.json`.
TUI settings are in `/sandbox/.config/opencode/cli.json`; there is no
project-level TUI file. The image also vendors the pinned
`opencode-v2-double-ctrl-c` TUI plugin into global discovery at
`/sandbox/.config/opencode/plugins/opencode-v2-double-ctrl-c/` (version pin
`OPENCODE_DOUBLE_CTRL_C_VERSION`, upstream defaults: the first `Ctrl+C` never
quits — it stashes typed text or interrupts a running turn — and a second
press within 1500ms exits). No `cli.json` plugin entry is needed; discovery
loads it locally with no registry lookup at startup. If a single `Ctrl+C`
still quits because another binding wins, remap the exit binding without
touching the image, e.g.
`{ "keybinds": { "app.exit": "ctrl+d,<leader>q" } }`.

For OpenCode launches through `exoshell-agent`, a non-empty `TAVILY_API_KEY`
selects Tavily web search through disposable `OPENCODE_CONFIG_CONTENT`, without
writing a project file or serializing the credential. Explicit inline provider
selection or `websearch: false` is preserved; otherwise the startup selection
overrides file-based search settings. Without the key, search settings are
unchanged. Rebuild the base and dependent images to enable this behavior.
See [Tavily setup](../../docs/integrations/web-search.md#tavily-web-search).

`exoshell-agent` prepares Codex authentication before starting the requested
Codex command. With a non-empty `OPENAI_API_KEY`, it runs
`codex login --with-api-key` and supplies the attached provider's placeholder
through stdin, refreshing the login on each launch. Codex stores that value in
`CODEX_HOME/auth.json` (normally `/sandbox/.codex/auth.json`) with private
permissions; the real provider key remains outside the sandbox. Login failure
stops startup without printing captured output. Without the environment value,
Codex uses its normal login flow. Bare commands can reuse the prepared login
but do not initialize it themselves. Rebuild the base and all derived image
layers to enable this behavior. See [ADR-0033](../../adrs/adr0033-provider-backed-codex-login.md).

Small, sandbox-specific instructions for operational issues and image-provided
tools live in `agent-instructions/`. The image installs them as root-owned,
readable files under `/etc/exoshell/instructions/`. At build time,
`render-agent-instructions.py` combines the Markdown files in filename order
and adds the content to Codex's top-level `developer_instructions` in
`/etc/codex/config.toml` and Claude's managed `/etc/claude-code/CLAUDE.md`.
OpenCode lists the individual installed files explicitly in its global
configuration. Add new files to that list as well as the source directory.

These instructions load for direct agent launches as well as launches through
`exoshell-agent`, independently of `CODEX_HOME` and `CLAUDE_CONFIG_DIR`.
Codex treats them as developer instructions; higher-precedence configuration
can replace the entire value. Claude's managed memory supplies behavioral
guidance, not technical enforcement. Rebuild the base and derived images after
changing the sources. See [ADR-0032](../../adrs/adr0032-shared-image-agent-instructions.md)
and [derived-image instructions](../../docs/customize/images.md#shared-agent-instructions).

Atlassian MCP is disabled by default. `exoshell-agent` enables it at startup
only with a non-empty provider credential placeholder. Runtime overrides
control the `atlassian` entry even when a project config disagrees. Claude's
non-secret MCP template is installed at `/etc/exoshell/claude-atlassian.json`;
the helper registers it in `/sandbox/.claude/.claude.json` only when enabled.
`CLAUDE_CONFIG_DIR=/sandbox/.claude` keeps mutable Claude state within the
existing writable policy. See [Atlassian setup and smoke checks](../../docs/integrations/atlassian.md#atlassian-rovo-mcp).

## Agent skills

This image ships the official version-matched `glab` skill and ExOShell skills for
GitLab and GitHub. The ExOShell skills explain host selection, provider-backed credentials, and policy
behavior; they do not contain credentials or host-specific configuration.
Skills are available through `/sandbox/.agents/skills` and symlinked into
`/sandbox/.claude/skills` for Claude Code discovery.

No credentials, kubeconfig, host home, or agent user configuration are copied
into the image. The launcher attaches optional host files; the image helper
initializes GWS placeholders when all three provider credentials are available.
It also recomputes Atlassian MCP state from the attached credential at each
supported agent startup.

## Smoke checks

After launching a sandbox:

```bash
id -un
printf '%s\n' "$HOME" "$PWD"
command -v codex claude opencode gws glab oc kubectl uv uvx rg fd ast-grep jq pre-commit pytest oras yq tkn
touch /workspace/.openshell-write-test
rm /workspace/.openshell-write-test
```

The expected user is `sandbox`, home is `/sandbox`, and the write-test file is
owned by the host user.
