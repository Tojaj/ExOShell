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
   against the user. This is the main adversary.
2. **A malicious repository** that also ships configuration the launcher might
   load (see "Untrusted launcher configuration").
3. **Malicious code the agent runs**: dependencies, build scripts, tests.

Out of scope: a hostile host user, a compromised gateway or kernel, and
malicious images or policies the user chose to use.

## Boundaries and controls

| Boundary | Control |
| --- | --- |
| Agent to host filesystem | Only the project (or the configured share) is mounted at `/workspace`; the rest of the host is absent. Other paths are limited by the policy's Landlock rules. A share at `$HOME` or above needs `--allow-broad-share`. |
| Agent to network | The policy lists destinations per binary. Provider endpoints are enforced. Some auxiliary traffic is only audited. |
| Agent to credentials | Provider credentials are placeholders; OpenShell substitutes them only on permitted requests to the provider's endpoints. |
| Sandbox to host process | Rootless Podman; a bind-mount admission opt-out is documented and requires trusting gateway users (ADR-0025). |
| Session to session | Agent state is discarded on exit by default (`--no-keep`). |
| Config to launcher | See below. |

## Untrusted launcher configuration

A `.exoshell.local.toml` in the working directory decides the mounted share,
kubeconfig, policy, image, providers, and imported skills and instructions. A
cloned repository can ship one, so the launcher:

- refuses a file that Git tracks (use `--config` to choose one deliberately);
- applies another one only after the user trusts its path and content hash,
  stored in `~/.local/state/exoshell/trusted-configs.toml` where the agent
  cannot write (ADR-0058);
- requires `--allow-broad-share` for a share at `$HOME` or above, which a config
  cannot set;
- refuses a `kubeconfig` that does not look like one.

Residual risk: files a trusted config references (policy, skills, instructions)
are not hashed, and a policy or config kept inside the shared project can be
rewritten by the agent for the next launch. Keep them outside shared trees.

## Threats and residual risks

| Threat | Status |
| --- | --- |
| Agent exfiltrates a provider credential | Mitigated: only placeholders exist in the sandbox; they work only on the provider's endpoints. |
| Agent uses a provider credential against its own endpoint | Not prevented. Anything the token can do on an allowed endpoint, the agent can do. Attach only the providers and registries a task needs. |
| Agent misled by a mail, web page or issue writes to Google, GitHub or GitLab.com | Mitigated by the baseline policy: provider writes need an overlay. Not mitigated with `policies/permissive.yaml` (ADR-0079). |
| Agent exfiltrates project content | Partly mitigated by the egress policy. Audited endpoints and the inference provider can receive project content. |
| Agent reads a mounted kubeconfig | Not prevented. The file is readable in the sandbox; mount a limited one or none. |
| Agent modifies project files to attack the host later | Not prevented. Git hooks, CI files, build scripts, `.envrc`, and editor tasks run on the host when you use them. Review diffs before running them. |
| Hostile config selects a broad share, weak policy, or host-file import | Mitigated by the trust step; see above. |
| Container escape | Relies on rootless Podman and the kernel; not addressed here. |
| Compromised or malicious image, policy, or provider profile | Out of scope. |

## Keeping this current

Change this document with any change to mounts, policy defaults, provider
credential handling, or config loading, and add an ADR for the decision.
