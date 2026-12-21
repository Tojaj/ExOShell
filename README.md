<!-- markdownlint-disable MD033 MD041 -->

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/brand/assets/ExOShell-dark.jpg">
  <source media="(prefers-color-scheme: light)" srcset="docs/brand/assets/ExOShell-light.jpg">
  <img alt="ExOShell" src="docs/brand/assets/ExOShell-light.jpg" width="430">
</picture>

<!-- markdownlint-enable MD033 MD041 -->

# ExOShell

**Give your coding agent the project, not your whole machine.**

ExOShell runs Codex, Claude Code, or OpenCode against a local project inside a
disposable [NVIDIA OpenShell](https://docs.nvidia.com/openshell/) sandbox on
rootless Podman. One command, and the agent sees your project and nothing else.

![ExOShell launching an OpenCode session in a sandbox](docs/brand/assets/exoshell-demo.gif)

```bash
exoshell agent /path/to/project
```

## Why sandbox a coding agent?

Coding agents run shell commands, install packages, and read text nobody on
your team wrote: issues, web pages, dependencies, MCP output. Any of that can
carry instructions aimed at the agent.

- **Prompt injection is the real risk.** A hostile README or issue can talk a
  well-behaved model into working for the attacker, and the model has no way to
  tell the difference.
- **Unsandboxed, the agent is you.** It can read your SSH keys and API tokens,
  touch every other project, and reach services on your internal network.
- **Approval prompts wear out.** People click through them. A sandbox bounds the
  damage up front, so you can approve less without betting your machine.

A sandbox does not make the agent behave. It limits what a misbehaving agent can reach.

## Why ExOShell, if OpenShell exists?

OpenShell is the isolation engine: sandboxes, policy enforcement, and credential
handling. ExOShell is the ready-to-run setup on top of it, so you do not have to
assemble one yourself.

| ExOShell adds | So you get |
| --- | --- |
| **A launcher** | One command that shares only the project you choose, with guardrails against accidentally exposing more. |
| **A pinned tools image** | Codex, Claude Code, OpenCode, and common CLIs, ready to go. Build it locally or [pull the base image from ghcr](sandboxes/exoshell-base/README.md). |
| **Provider profiles** | The agent holds placeholders. OpenShell substitutes the real credentials only on permitted requests, so long-lived secrets stay on the gateway host. |
| **Baseline policies** | Filesystem, process, and network rules to start from, with provider endpoints enforced. |
| **A customization seam** | Site-specific images, policies, and profiles live in [a separate repository](docs/customize/index.md), so this one stays portable. |

### What ExOShell wires up for you

- **Your Git identity.** Commits made in the sandbox carry the `user.name` and
  `user.email` from your project's Git config, with no setup inside the sandbox.
- **Your skills and instructions.** Pull in your own agent skills and guidance
  files, or add a line of instruction text, for every session.
- **Forges.** GitHub and GitLab through `gh`, `glab`, and Git over HTTPS, with
  credentials kept behind placeholders.
- **Google Workspace.** The `gws` CLI, using OAuth credentials that stay out of
  the sandbox.
- **Atlassian.** Jira and Confluence through the Atlassian Rovo MCP server.
- **Web search.** Tavily search, selected automatically in OpenCode when you
  attach the provider.
- **Ready-made provider profiles** for opt-in, read-only access to npm, PyPI,
  Go, Cargo, APT, and container registries. These are policy and credential
  profiles you attach, not launcher logic.

See [integrations](docs/integrations/index.md) for setup.

## What you get per session

- Only the project you choose is mounted, or a larger source tree if you opt in.
- Supported long-lived credentials stay behind provider-backed placeholders.
- The sandbox and agent state are discarded on exit; edits to the mounted project stay.
- Switch between Codex, Claude Code, and OpenCode with `--agent`.

## Honest limits

The agent can modify the project you share, so keep it under version control.
The baseline audits general network traffic and enforces provider endpoint
boundaries; it is not a blanket network deny. A mounted kubeconfig stays readable
in the sandbox. The [threat model](THREAT_MODEL.md) spells out what ExOShell
protects and where that protection ends.

**[Documentation](https://tojaj.github.io/ExOShell/)** ·
**[Get started](docs/get-started.md)** ·
**[Daily use](docs/guide/run-an-agent.md)**

## Prerequisites

A Linux gateway host with rootless Podman, Git, Python 3.14+, OpenShell 0.1.12,
and an inference credential for your chosen backend (an API key, or a Claude
subscription setup token for Claude Code). Follow the
[setup guide](docs/get-started.md) to configure the gateway, build images,
and create your first provider.

## Usage

Once configured, run the launcher from the project you want to work on. With
no path it uses your current directory as the project:

```bash
cd /path/to/project
exoshell agent
```

Or pass the project explicitly, and pick an agent:

```bash
exoshell agent /path/to/project
exoshell agent --agent claude /path/to/project
exoshell agent --agent opencode /path/to/project
exoshell agent --help
```

Install the command from a checkout with `uv tool install .` or `pipx install .`
(see [Get started](docs/get-started.md)); `./run-exoshell-agent.sh` runs the same
launcher from a checkout without installing. Edits to the mounted project persist;
sandbox and agent state are discarded on exit. See
[Daily use](docs/guide/run-an-agent.md) for options.

## Explore

- [Integrations](docs/integrations/index.md): inference, forges, packages, and MCP.
- [Customize](docs/customize/index.md): images, policies, and private infrastructure.
- [Troubleshooting](docs/reference/troubleshooting.md) and [upgrade guides](docs/reference/upgrade-openshell-0.1.12.md).
- [Architecture](ARCHITECTURE.md), [threat model](THREAT_MODEL.md), and [ADRs](adrs/).
- [Contributing and documentation preview](CONTRIBUTING.md).

Licensed under [Apache-2.0](LICENSE).
