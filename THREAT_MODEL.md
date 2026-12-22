# Threat model

ExOShell runs a coding agent against a local project inside a disposable
OpenShell sandbox. This document says what it protects, from whom, and where the
protection ends. For how the pieces work, see [ARCHITECTURE.md](ARCHITECTURE.md);
the ADRs record why each control exists.

## Assets

- The host beyond the share: home directory, SSH keys, other projects, shell
  startup files.
- The shared project files, which the agent can always modify.
- Long-lived credentials: API keys, forge and registry tokens, subscription
  tokens.
- A mounted kubeconfig and the clusters it reaches.
- The host's network position (internal services reachable from the sandbox).

## Trust assumptions

The model assumes these are not malicious or compromised:

- The user, the gateway host, and the user's own configuration, images, and
  policies.
- OpenShell (policy enforcement, credential substitution, the supervisor),
  rootless Podman, and the kernel's container isolation.
- Provider endpoints (for example the inference API and GitHub).
- Third-party and customization images, policies, and provider profiles. Whom to
  trust there is the user's decision; ExOShell does not vet them.

## Adversaries

1. **A manipulated agent.** Prompt injection from repository content, web
   pages, issues, MCP servers, or dependencies makes a well-meaning agent act
   against the user. This is the main adversary. It can also prepare files in the
   shared project for a later session.
2. **A malicious repository** that also ships configuration the launcher might
   load (see "Untrusted launcher configuration").
3. **Malicious code the agent runs**: dependencies, build scripts, tests.
4. **A tampered download**: a replaced base image, tool or package between its
   publisher and the user.

Out of scope: a hostile host user, a compromised gateway or kernel, and
malicious images or policies the user chose to use.

## Boundaries and controls

| Boundary | Control |
| --- | --- |
| Agent to host filesystem | Only the project (or the configured share) is mounted at `/workspace`; the rest of the host is absent. Other paths are limited by the policy's Landlock rules. A share at `$HOME` or above needs `--allow-broad-share`. |
| Agent to network | The policy lists destinations per binary. Provider endpoints are enforced. Some auxiliary traffic is only audited. |
| Agent to credentials | Provider credentials are placeholders; OpenShell substitutes them only on permitted requests to the provider's endpoints. Exception: the Google access token (see below). |
| Sandbox to host process | Rootless Podman; a bind-mount admission opt-out is documented and requires trusting gateway users (ADR-0025). |
| Session to session | Agent state is discarded on exit by default (`--no-keep`). |
| Config to launcher | See "Untrusted launcher configuration". |
| Publisher to user | Published images and release files have build provenance; `exoshell image pull` checks it when `gh` is installed (ADR-0082). Tools in the image are pinned by version, and direct downloads by checksum (ADR-0074). |

## Untrusted launcher configuration

A `.exoshell.local.toml` in the working directory decides the mounted share,
kubeconfig, policy, image, providers, and imported skills and instructions. A
cloned repository can ship one, so the launcher:

- refuses a file that Git tracks (use `--config` to choose one deliberately);
- applies another one only after the user trusts its path and content hash,
  stored in `~/.local/state/exoshell/trusted-configs.toml` where the agent
  cannot write (ADR-0058). The prompt shows every setting, with control characters
  escaped;
- refuses a skill or instruction path when a link in the shared directory leads
  outside it (ADR-0081);
- warns when the policy is inside the shared directory, and offers `builtin:NAME`
  for shipped policies, which a project cannot replace (ADR-0080);
- requires `--allow-broad-share` for a share at `$HOME` or above, which a config
  cannot set;
- refuses a `kubeconfig` that does not look like one.

Residual risk: files a trusted config references (policy, skills, instructions)
are not hashed, and a policy or config kept inside the shared project can be
rewritten by the agent for the next launch. Keep them outside shared trees. The link
check knows only the current share, not directories shared by earlier launches or
`--no-share` runs, and another sandbox that shares the directory could change a file
between the check and the copy.

## Threats and residual risks

| Threat | Status |
| --- | --- |
| Agent exfiltrates a provider credential | Mitigated, except for Google Workspace: only placeholders exist in the sandbox; they work only on the provider's endpoints. |
| Agent exfiltrates the Google access token | Not prevented. `gws` exchanges the refresh token inside the sandbox and receives a real access token (ADR-0002). It is valid for about an hour, carries every scope the user granted, and works outside the sandbox, where the policy's read-only rules do not apply. The refresh token and client secret stay hidden. Grant only the scopes you need. [Issue 95](https://github.com/Tojaj/ExOShell/issues/95) proposes a fix. |
| Agent uses a provider credential against its own endpoint | Not prevented. Anything the token can do on an allowed endpoint, the agent can do. Attach only the providers and registries a task needs. |
| Agent misled by a mail, web page or issue writes to Google, GitHub or GitLab.com | Mitigated by the baseline policy: provider writes need an overlay. Not mitigated with `policies/permissive.yaml` (ADR-0079). |
| Agent exfiltrates project content | Partly mitigated by the egress policy. Audited endpoints and the inference provider can receive project content. |
| Agent reads a mounted kubeconfig | Not prevented. The file is readable in the sandbox; mount a limited one or none. |
| Agent modifies project files to attack the host later | Not prevented. Git hooks, CI files, build scripts, `.envrc`, and editor tasks run on the host when you use them. Review diffs before running them. |
| Hostile config selects a broad share, weak policy, or host-file import | Mitigated by the trust step; see above. |
| Agent plants a link to pull a host file into the next sandbox | Mitigated for skills and instructions in the current share (ADR-0081). |
| Someone replaces the published image | Detected by `exoshell image pull` when `gh` is installed. Not detected when the gateway pulls the image itself. |
| Known vulnerabilities in the image | Partly mitigated: the image is rebuilt daily for Ubuntu updates and scanned; findings do not block publishing. |
| A compromised upstream release or indirect dependency enters the image | Not prevented. Checksums only show that a pinned file did not change later. |
| Container escape | Relies on rootless Podman and the kernel; not addressed here. |
| Malicious third-party image, policy, or provider profile the user chose | Out of scope. |

## Keeping this current

Change this document with any change to mounts, policy defaults, provider
credential handling, config loading, or publishing, and add an ADR for the decision.
