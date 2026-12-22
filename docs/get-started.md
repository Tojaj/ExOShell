# Get started

This guide takes you from a Linux host to your first disposable agent session.
Run these commands **on the gateway host** — the machine running the OpenShell
gateway, which on a single-machine setup is the Linux box in front of you — and
from your ExOShell checkout unless stated otherwise. The gateway creates and
supervises *sandboxes*: the disposable containers your agent runs in. The
[glossary](glossary.md) defines the rest of the vocabulary used across this site.

## 1. Prepare the host

You need:

- Rootless Podman, Git, and Python **3.14 or newer**.
- NVIDIA OpenShell **0.1.12** (exclusive target; v0.1.5 support dropped),
  with an authenticated, running gateway.
- An inference credential for the provider you choose below: an API key, or,
  for Claude Code only, a subscription setup token from `claude setup-token`
  on a Pro/Max/Ultra/Team/Enterprise plan.

The gateway talks to Podman through its API socket, which the `podman` command
itself does not need. Enable it for your user:

```bash
systemctl --user enable --now podman.socket
```

Install OpenShell 0.1.12 from `ai-openshell/openshell` (the repository moved
from `NVIDIA/OpenShell`; install from
`raw.githubusercontent.com/ai-openshell/openshell/main/install.sh`).
If upgrading an existing installation, follow the [0.1.12 migration
guide](reference/upgrade-openshell-0.1.12.md).

```bash
git clone https://github.com/Tojaj/ExOShell.git
cd ExOShell
uv tool install .      # or: pipx install .
openshell --version
openshell status
```

This installs the `exoshell` command. It is not on PyPI yet, so install from
the checkout. For Tab completion, add `eval "$(exoshell completion bash)"` to `~/.bashrc`
(zsh: `exoshell completion zsh`). To run from the checkout without installing (for development),
use `bin/exoshell` wherever this guide says `exoshell`.

## 2. Configure the gateway

Merge these settings into `~/.config/openshell/gateway.toml` on the gateway host.
Preserve unrelated settings and restart the gateway through your installation's
normal service management after changing them.

```toml
[openshell]
version = 2

[openshell.gateway]
compute_driver = "podman"
# Set driver_dir here only when customized (v0.1.11 moved it from the
# driver table to the gateway scope). Do not set gateway_port or
# guest_tls_ca in [openshell.drivers.*] — v0.1.11 rejects them.

[openshell.drivers.podman]
allow_driver_config = true
enable_bind_mounts = true
# Map your host user onto the image's `sandbox` account (1000:1000), so the
# sandbox can write your project files. See ADR-0070.
userns = "keep-id:uid=1000,gid=1000"

[openshell.drivers.podman.resource_admission]
enabled = false
```

Run `openshell-gateway config preflight`
after editing: since v0.1.12 the gateway auto-merges `gateway.d/*.toml`
drop-ins next to `--config`, so verify no unexpected fragment changes the
result. Set `OPENSHELL_GATEWAY_CONFIG_DIR=` or `--config-dir ""` to disable
drop-ins when a strict single file is required.

The gateway refuses to start without OIDC, mTLS user/operator auth, or
gateway JWTs since v0.1.6. For trusted local development only, set
`allow_unauthenticated_users = true` under `[openshell.gateway.auth]`.
Upgrade gateway, CLI, driver binaries (`compute-driver-podman`), and
supervisor/sandbox runtime images together — v0.1.6 changed the sandbox
control connection direction and v0.1.11 runs drivers as separate binaries,
so old/new mixes are rejected. Restart the gateway through your
installation's normal service management after changing settings. Stopping
the gateway now stops its sandboxes via the driver.

!!! warning "Use a trusted local gateway"
    These settings permit caller-selected host bind mounts and disable Podman
    resource admission. Use this setup only where gateway users are trusted to
    choose host paths. See [ADR-0025](https://github.com/Tojaj/ExOShell/blob/main/adrs/adr0025-podman-bind-mount-admission.md).

If sandboxes must reach services behind a private certificate authority, set
`additional_ca_bundle` in the canonical `[openshell.supervisor.network]` table
(v0.1.7+; old `[openshell.drivers.podman]` key deprecated, rejected in driver
JSON on v0.1.12 — keep it only as fallback during transition); see
[private CA trust](customize/images.md#private-ca-for-inspected-podman-https-egress).

## 3. Pull the image

```bash
exoshell image pull
```

This pulls the published tools image (`ghcr.io/tojaj/exoshell-base`, tagged with
the ExOShell version; development versions follow its `main` tag). No local
build is needed: the gateway's `userns = "keep-id:uid=1000,gid=1000"` maps your
host user onto the image's `sandbox` account, so files you and the sandbox
create in the project belong to you. The gateway also pulls the image on first
launch if you skip this.

With the [GitHub CLI](https://cli.github.com/) installed, the command also checks that
this project's workflow built the image. This needs no GitHub login. Without `gh` you
get a warning, and `--no-verify` skips the check. If the registry package is not public, run
`podman login ghcr.io` first. `exoshell doctor` checks the image and, when the
gateway configuration is on this host, its `userns` setting.

To build the tools image from your checkout instead (it installs the agent CLIs,
so expect several minutes), run
`podman build -t exoshell-base sandboxes/exoshell-base` and launch with
`--image localhost/exoshell-base:latest`.

## 4. Set up one inference provider

A *provider profile* defines a reusable provider type: which credential it
carries and which endpoints and binaries may use it. A *provider instance* is
one local copy of that type holding your actual key, which OpenShell resolves
into permitted requests so the agent only ever sees a placeholder. See
[providers](integrations/index.md) for the full rules.

The shortest route is `exoshell providers add exoshell-codex-cli` (or the
profile ID you need): it imports the profile and creates the instance, asking
for the key without echo. The tabs below show the same steps with `openshell`.

Choose one tab. Import the profile once, then create its credential-bearing
instance. The credential command prompts for the API key; keep keys out of
configuration files and command-line literals.

=== "Codex"

    ```bash
    openshell provider profile lint -f provider-profiles/provider-codex-cli.yaml
    openshell provider profile import -f provider-profiles/provider-codex-cli.yaml
    openshell provider create --name exoshell-codex \
      --type exoshell-codex-cli --credential OPENAI_API_KEY
    ```

    ```bash
    exoshell agent --agent codex \
      --policy builtin:policy --provider exoshell-codex /path/to/project
    ```

=== "Claude Code"

    ```bash
    openshell provider profile lint -f provider-profiles/provider-claude-code-cli.yaml
    openshell provider profile import -f provider-profiles/provider-claude-code-cli.yaml
    openshell provider create --name exoshell-claude-code \
      --type exoshell-claude-code-cli --credential ANTHROPIC_API_KEY
    ```

    ```bash
    exoshell agent --agent claude \
      --policy builtin:policy --provider exoshell-claude-code /path/to/project
    ```

=== "OpenCode (OpenRouter)"

    ```bash
    openshell provider profile lint -f provider-profiles/provider-opencode-openrouter.yaml
    openshell provider profile import -f provider-profiles/provider-opencode-openrouter.yaml
    openshell provider create --name exoshell-opencode-openrouter \
      --type exoshell-opencode-openrouter --credential OPENROUTER_API_KEY
    ```

    ```bash
    exoshell agent --agent opencode \
      --policy builtin:policy --provider exoshell-opencode-openrouter /path/to/project
    ```

    Select an OpenRouter model in the agent. Do not use `/connect`, which writes
    readable credentials; the attached provider supplies the key placeholder.

For a Claude subscription instead of an API key, follow the
[setup-token section](integrations/inference.md#claude-code-subscription-setup-token)
and configure `exoshell-claude-code-subscription` for `claude`. Never attach
it together with the API-key provider above: Claude Code prefers
`ANTHROPIC_API_KEY` over `CLAUDE_CODE_OAUTH_TOKEN`.

Replace `/path/to/project` with an existing host directory. `builtin:policy`
is this project's portable baseline *policy* (`policies/policy.yaml`): the file that
decides which paths and network destinations the sandbox may use. A policy is mandatory, so the
launcher stops when none is selected; see [custom policies](customize/policies.md)
to adapt it.

Ask the agent to report its user and working directory: expect `sandbox` and
`/workspace` when only the project is shared. Then leave the agent with `/exit`
or Ctrl-D: the sandbox and everything written outside the project are deleted,
while edits inside the project remain on the host.

Already imported a profile? Use the [update procedure](integrations/index.md#provider-lifecycle)
instead of importing it again. See [inference providers](integrations/inference.md)
for other backends and authentication details.

## 5. Make subsequent launches shorter

Create an ignored `.exoshell.local.toml` in the ExOShell checkout with only the
settings you need. For the Codex example:

```toml
policy = "builtin:policy"
agent = "codex"
providers = ["exoshell-codex"]
```

From that checkout, launch with:

```bash
exoshell agent /path/to/project
```

Configuration discovery starts in the caller's current directory. To call the
launcher from elsewhere, pass `--config /path/to/ExOShell/.exoshell.local.toml`
or set up a [user configuration](guide/configuration.md).

Add [package registry providers](integrations/registries.md) when your project
needs dependency downloads, and [forge providers](integrations/forges.md) for
GitHub or GitLab access. Neither is required for the first inference session.
