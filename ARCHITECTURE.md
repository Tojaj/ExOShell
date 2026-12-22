# Architecture

ExOShell runs Codex, Claude Code, or OpenCode against a local project inside a
disposable [NVIDIA OpenShell](https://github.com/NVIDIA/OpenShell) sandbox on
rootless Podman. It adds what OpenShell does not: a portable image, a launcher
that shares only what you select, and provider profiles that keep long-lived
credentials out of the sandbox.

This file is the mental model for contributors: what the pieces are, who trusts
whom, and which rules must keep holding. It deliberately omits mechanics.

| Question | Where to look |
| --- | --- |
| How do I use or configure it? | [docs/](docs/index.md) |
| Why was it built this way? | [adrs/](adrs/) |
| What exactly must work? | `tests/` and [acceptance checks](docs/reference/acceptance.md) |
| What does it protect against? | [THREAT_MODEL.md](THREAT_MODEL.md) |

When these disagree with this file, fix the file that is wrong in the same PR.

## Overview

```text
 HOST                                  │  SANDBOX (disposable container)
                                       │
 .exoshell.local.toml + CLI flags      │   exoshell-agent  (image helper)
          │                            │        │ init: git identity, skills,
          ▼                            │        │ instructions, provider setup
  exoshell agent                       │        ▼
   src/exoshell/launcher.py            │   Codex / Claude Code / OpenCode
          │ openshell sandbox create   │        │              │
          ▼                            │        ▼              ▼
 OpenShell gateway ── Podman ──────────┼─►  /workspace      outbound HTTPS
   policy + provider placeholders      │   (selected share)       │
                                       │                          ▼
 project dir ──── bind mount ──────────┼─►                OpenShell proxy
 provider instances (real secrets)     │                  swaps placeholders,
          stay on the host side ───────┼─────────────────► enforces policy
                                       │                          │
                                       │                          ▼
                                       │                   permitted endpoints
```

The boundary that matters is the vertical line: real credentials, the rest of
the host filesystem, and the launcher configuration stay on the left.

## Invariants

A change that breaks one of these needs an ADR and a conversation first.

1. **Least share.** The sandbox sees only the selected project (or share)
   at `/workspace`. Widening it beyond the home directory is an explicit,
   CLI-only act.
2. **Placeholders, not secrets.** Agents hold provider placeholders; OpenShell
   substitutes real values only on permitted requests. The exception is a
   mounted kubeconfig, whose credentials are readable in the sandbox.
3. **Policy is required.** A launch uses the selected policy or, with
   `--no-policy`, OpenShell's own selection. There is no silent default.
4. **Credentials and policy are separate.** Provider profiles bind
   credentials and endpoints. Policies grant filesystem, process, and network
   access. A forge host setting configures CLIs and never grants either.
5. **Untrusted config stays untrusted.** A working-directory config is applied
   only if Git does not track it and the user has trusted its content.
6. **Disposable state.** Agent state dies with the container by default;
   project files and explicitly shared paths are the only things that persist.
7. **Portable sources.** No personal IDs, hostnames, or secrets in this
   repository. Site-specific profiles, policies, and images live in a
   [separate customization repository](docs/customize/index.md).
8. **Declare once.** Endpoints, for example forge GraphQL, are declared in
   one place so overlays can change them without conflicts.

## Components and trust

| Component | Role | Trusts / is trusted by |
| --- | --- | --- |
| Launcher (`src/exoshell/launcher.py`) | Validates input, resolves paths, builds the `openshell` command | Trusts the user and their config once trusted; trusted by nothing in the sandbox |
| Gateway, Podman, supervisor | Create the sandbox, mount paths, enforce policy, run the inspecting proxy | Trusted for isolation. Gateway users choose host paths ([ADR-0025](adrs/adr0025-podman-bind-mount-admission.md)) |
| Image (`sandboxes/`) | Pinned agents and tools, non-secret defaults | Built from this repo or a derived image of the user's choice |
| `exoshell-agent` helper | Runs inside the image, initializes integrations, then replaces itself with the agent | Trusts only its environment and mounted snapshots |
| Agent | Runs untrusted-by-default code and prompts | Trusted by no one; contained by the policy |
| Provider endpoints | Inference, forges, registries, MCP | Assumed honest; reachable only per policy |

## Images and identity

The base image (`sandboxes/exoshell-base`) starts from a pinned NVIDIA base
image and adds pinned agent CLIs, tools, and shared agent instructions rendered
into each agent's native config. Versions are pinned in the Dockerfile, not
repeated here ([ADR-0011](adrs/adr0011-pin-sandbox-cli-versions.md),
[ADR-0051](adrs/adr0051-nvcr-minimal-base-image.md)).

The image creates `sandbox` with a fixed UID/GID (1000:1000), and the gateway's
`userns = "keep-id:uid=1000,gid=1000"` maps the host user onto it at runtime, so
rootless Podman can write bind-mounted files with the published image and no
personal numeric identity is committed
([ADR-0070](adrs/adr0070-runtime-uid-remap-with-parameterized-keep-id.md)). The
machine-local layer that earlier versions built (`exoshell-local`) is gone. Organizations derive further images for CA
trust or extra tools; a launch hook lets them extend startup
([ADR-0049](adrs/adr0049-derived-image-agent-launch-hook.md)). Coupling to
remember: tool install paths in the image must match what the policy and
provider profiles allow.

## Launch flow

1. **Configuration.** Exactly one config file is chosen: `--config`, then the
   working directory, user, and system locations. CLI flags override it.
   ([ADR-0034](adrs/adr0034-launcher-config-discovery.md),
   [ADR-0058](adrs/adr0058-untrusted-working-directory-config.md))
2. **Share.** The host project maps below `/workspace`. `--no-share` skips
   the project and kubeconfig mounts for a throwaway workspace
   ([ADR-0037](adrs/adr0037-optional-host-sharing.md)).
3. **Inputs.** Selected skills and instructions are copied into private,
   read-only snapshots; Git identity and forge hosts become environment.
4. **Sandbox.** The launcher calls `openshell sandbox create` with the policy,
   providers, labels (`managed-by`, project, agent, policy source file), and
   `--no-keep` unless `--keep` is given.
5. **Start.** The image helper validates the project path, runs integration
   init (see below), changes into the project, and execs the agent.

## Policies, providers, overlays

- **Policy** (`policies/policy.yaml`, selected as `builtin:policy`, is the portable
  baseline) controls
  filesystem, process, and network. General traffic is audited; provider
  endpoints are enforced. `policies/permissive.yaml` is an opt-in variant with
  Google, GitHub and GitLab.com writes
  ([ADR-0079](adrs/adr0079-google-access-through-provider-and-permissive-policy.md)).
- **Provider profiles** (`provider-profiles/`) define credential bindings and
  endpoint rules. A profile is a shape; a provider **instance** holds a local
  credential ([ADR-0031](adrs/adr0031-namespaced-provider-identities.md)).
  Attach only what a session needs.
- **Overlays** (`policy-overlays/`) change network rules on a running
  sandbox, for example to allow pushes, and can be reverted to the policy
  it was created with
  ([ADR-0006](adrs/adr0006-policy-overlays-for-external-write-access.md),
  [ADR-0078](adrs/adr0078-policy-apply-command-and-revision-revert.md)).
- **Inference traffic** uses OpenShell's native body classification; body
  rewriting stays off except where documented
  ([ADR-0042](adrs/adr0042-native-inference-body-classification.md)).

## Startup init and persistence

The `exoshell providers` commands are layered. `exoshell.providers` holds a
UI-free core: a gateway that is the only code running `openshell provider ...`,
profile definitions, semantic refresh, status, and credential sources (kept in
code, never read from profile YAML). Flows (`add`, `rotate`, `sync`, `remove`)
return results and never print, prompt or exit; they talk to the user through a
`Prompter`. The command modules and the terminal prompter are a thin shell over
that core, so a TUI can be added later without changing it.

Provider-backed setup runs in the helper from the environment it receives, so a
provider change needs a fresh launch. Bare agent subcommands bypass it.

| Integration | Enabled when | Writes |
| --- | --- | --- |
| Codex login | `OPENAI_API_KEY` set | Saved login under `CODEX_HOME` |
| Web search, Atlassian MCP | Their provider values set | Disposable agent config |
| Google Workspace | All three GWS values set; none skips; partial fails | Private credentials in tmpfs `/tmp/gws` |
| Skills, instructions | Selected at launch | Copies under `/sandbox/.agents`, agent instruction file |

| State | `--no-keep` (default) | `--keep` | `--no-share` |
| --- | --- | --- | --- |
| Project files | Persist on host | Persist | Discarded |
| Agent state (`/sandbox`) | Discarded | Kept in container | Discarded |
| Imported skills, instructions | Discarded | Kept | Discarded |
| `/tmp/gws` | Never persisted | Never persisted | Never persisted |

## Customization and repository map

Everything site-specific belongs in a separate repository that points at an
upstream checkout and uses the existing CLI and config. The launcher needs no
organization-specific logic.

| Path | Contents |
| --- | --- |
| `scripts/` | Launcher and sandbox helper scripts |
| `sandboxes/` | Base image, shared agent instructions |
| `policies/`, `policy-overlays/` | Baseline policy and runtime overlays |
| `provider-profiles/` | Credential bindings and endpoint rules |
| `docs/` | User, integration, and customization guides |
| `adrs/` | Decisions and their reasons |
| `tests/` | Unit tests; image tests run in CI |
