---
status: accepted
date: 2026-12-13
topics:
  - openshell-upgrade
  - gateway
  - providers
  - policy
---

# 50. Target OpenShell 0.1.12 exclusively

> Amended by [ADR-0070](adr0070-runtime-uid-remap-with-parameterized-keep-id.md),
> which replaces the host-UID image layer, and
> [ADR-0076](adr0076-drop-pre-release-compatibility.md), which removes the image
> markers. The OpenShell 0.1.5 guide is also gone.

## Context

OpenShell moved `NVIDIA/OpenShell` → `ai-openshell/openshell` with install
from `raw.githubusercontent.com/ai-openshell/openshell/main/install.sh`,
gateway/supervisor images to `quay.io/ai-openshell`, and community workload
`base` frozen by community retirement (`ghcr.io/nvidia/openshell-community/sandboxes/base:latest`
still pullable, no updates). Versioned docs moved to
`https://docs.nvidia.com/openshell/v0.1.12/` (`providers/profiles.md`,
`policies/schema.md`, `sandboxes/runtimes.md`, `gateways/configuration.md`).

Upstream v0.1.6–v0.1.12 breaking changes affecting ExOShell (exact SHAs
`bdb956f2cd65a635f1294fccf1d138d263bf650f` → `2b9b535669d7348d109ca3193a8114eb30d53435`):

- v0.1.8 #4886 placement hardening: `auth_style` selects placement, others
  ignored; without placement metadata static credentials resolve only in
  `Authorization` or via explicit body/WebSocket rewrite. Upgrade gateway before
  supervisor; re-import via resource-version (editing YAML alone is insufficient).
- v0.1.7 #3292/#5155 CA bundle: new canonical
  `[openshell.supervisor.network] additional_ca_bundle` for all first-party
  drivers; old `[openshell.drivers.podman]` key deprecated and rejected in
  v0.1.12 driver JSON (trust staged globally, delivered via `Configure`/argv).
- v0.1.11 #5914/#6035 driver split: Podman/Docker/VM via separate binaries,
  `gateway_port`/`guest_tls_ca` rejected in driver tables, `driver_dir` moved to
  `[openshell.gateway]`; stopping gateway stops sandboxes.
- v0.1.12 #5489 drop-ins: `gateway.d/*.toml` auto-merges over `gateway.toml`;
  `preflight` reports merged result.
- v0.1.6 #4821 gateway auth refusal without OIDC/mTLS/JWT; #4656 control
  connection direction (lockstep gateway+supervisor+runtime upgrade).
- v0.1.11 #5703/#5944 SSH host-key verification every connection; regenerate
  proxy commands/saved config; restart pre-upgrade CLIs.
- v0.1.8 #5278 symlink-through-writable-workspace fails launch; #5336 REST 403s
  on Upgrade (use `protocol: websocket`); v0.1.9 #5522 wildcards no longer cover
  private IPs alone (`allowed_ips`/exact needed); #5945 `^` in token paths rejected.
- v0.1.12 #6244 `firewall_rule.name` semantics; v0.1.7–12 OCSF 1.8.0-only,
  attribution via `resources[]`/`unmapped`, `version`/`active_generation`,
  Process Activity.
- v0.1.10 #5358 `policy lint` offline; #5822 registry move
  (`DEFAULT_SUPERVISOR_IMAGE_REPO` `ghcr.io/nvidia/openshell/supervisor` →
  `quay.io/ai-openshell/supervisor`); v0.1.8 #4968 `policy update --add-endpoint
  --allow-encoded-slash`; v0.1.12 #6202 `--gw`/`--ws` aliases.
- v0.1.11 #5745 `sandbox create` 60s mutation-lock retry + same-name wait
  (`--no-create-retry` restores fail-fast); #6014/#6020 direct-supervisor
  `65534:65534` + healthcheck (managed Podman path unaffected).

ExOShell bearer profiles already declare `auth_style: bearer` +
`header_name: authorization`; `header` profiles declare `x-api-key`. Registry
profiles carry no credentials (anonymous reads). Tavily assumes Bearer in
`Authorization` (verify live; body would need `request_body_credential_rewrite`
per `provider-gws-cli.yaml`). `exoshell providers update` (formerly `scripts/update-provider-profiles.sh`) refreshes
only `description`/`endpoints`/`binaries` — credential/`auth_style` changes need
manual export/edit/update. Launcher passes no `--gateway`/`--workspace`, uses no
SSH, and keeps default create retry.

Options considered: stay on v0.1.5 (rejected — upstream only ships 0.1.12
behavior, community base frozen, placements/CA/drivers/SSH all enforced);
dual-support 0.1.5+0.1.12 (rejected — exclusive target per migration scope,
compat shims only if trivial); adopt deferred K8s/service/secrets/OTLP/SPIFFE
surface now (rejected — not on Podman single-host path).

## Decision

We will target OpenShell 0.1.12 exclusively and drop v0.1.5 support.

We will configure private CA trust through canonical
`[openshell.supervisor.network] additional_ca_bundle`, keeping
`[openshell.drivers.podman] additional_ca_bundle` only as fallback during
transition, and remove CA-only `supervisor_image` overrides. This supersedes
[ADR-0043](adr0043-native-podman-additional-ca-bundle.md), whose Podman-table
key is deprecated under new upstream constraints.

We will keep disposable labeled sandboxes, overlay composition, GraphQL-once,
enumerated `googleapis`, GWS body rewrite, Git identity via env, pinned CLIs,
host-UID remap, native body classification (GWS exception isolated), and
Podman admission opt-out unchanged in architecture; 0.1.12 notes (lint
preflight, placement re-import, `driver_dir`/drop-in/`preflight`, SSH
regeneration, create-retry timing, firewall/OCSF query updates, `allowed_ips`
for private hosts) are minor clarifications to the existing ADRs, not new
decisions. We will adopt `policy lint`, the canonical CA key, `--gw`/`--ws`
docs aliases, `--allow-encoded-slash` CLI docs, and OCSF version/generation +
Process Activity as troubleshooting aids; we will defer suspend/resume,
`--timeout`/`--no-create-retry` code, workspace secrets, SPIFFE/discovery RBAC/
service auth/warm pools/app origin/TLS-listener/OTLP/GitHub App tokens/OAuth
`client_basic`/`resource`/`path_template /**`/K8s/Helm/VM specifics.

We will record the new base investigation separately: probe `quay.io/ai-openshell`
workload successor → digest-pin current `ghcr.io` base → worst case own
Fedora-minimal base preserving `USER sandbox`, `/sandbox`, policy paths,
ADR-0011 pins, and `/etc/exoshell/*-import-v1` markers.

## Consequences

- Gateway/CLI/drivers/supervisor/runtime must upgrade in lockstep; old images
  and `gateway.toml` retained until acceptance passes. `preflight` must show
  merged drop-ins clean; unexpected `gateway.d/` fragments now affect the gateway.
- Profiles must be linted on 0.1.12 and re-imported via resource-version;
  `credential_endpoint_mismatch` in `openshell logs` indicates a profile fix
  (policy widening alone does not widen bindings). Helper script limitation
  (no credential-field refresh) must be respected for placement changes.
- Policies must use target (non-symlink) paths, exact/`allowed_ips` for private
  IPs, and `protocol: websocket` for upgrades. `policy lint` joins unittest +
  CLI lint + builds + acceptance smokes.
- Operators must regenerate SSH config, expect longer create times by default,
  and update log queries to `unmapped.matched_policies`/`resources[]`/`version`.
- Docs/SPEC now state 0.1.12 exact; 0.1.5 guide retained for history,
  0.1.12 guide is normative. Downstream `my-policies/` + `gateway.d/` private-IP
  audit is post-migration follow-up, not blocking (baseline has no private IPs).

## References

- [0.1.12 upgrade guide](../docs/reference/upgrade-openshell-0.1.12.md)
- [ADR-0043](adr0043-native-podman-additional-ca-bundle.md) — superseded Podman-only CA decision
- [ADR-0006](adr0006-policy-overlays-for-external-write-access.md), [ADR-0010](adr0010-gitlab-provider-allow-encoded-slash.md), [ADR-0018](adr0018-ephemeral-labeled-sandboxes.md), [ADR-0019](adr0019-sandbox-lifecycle-for-agent-state.md), [ADR-0024](adr0024-opt-in-package-registry-providers.md), [ADR-0025](adr0025-podman-bind-mount-admission.md), [ADR-0031](adr0031-namespaced-provider-identities.md), [ADR-0035](adr0035-explicit-launcher-policy-selection.md), [ADR-0039](adr0039-ecosystem-runtime-downloads.md), [ADR-0044](adr0044-sandbox-policy-source-annotations.md), [ADR-0045](adr0045-unprivileged-first-phase-ci.md) — architectures unchanged; 0.1.12 notes appended as clarifications
- Upstream: [v0.1.12](https://github.com/NVIDIA/OpenShell/releases/tag/v0.1.12), [#4886](https://github.com/NVIDIA/OpenShell/pull/4886), [#3292](https://github.com/NVIDIA/OpenShell/pull/3292), [#5914](https://github.com/NVIDIA/OpenShell/pull/5914), [#5489](https://github.com/NVIDIA/OpenShell/pull/5489), [v0.1.12 profiles](https://docs.nvidia.com/openshell/v0.1.12/how-it-works/providers/profiles.md), [v0.1.12 schema](https://docs.nvidia.com/openshell/v0.1.12/how-it-works/policies/schema.md), [v0.1.12 runtimes](https://docs.nvidia.com/openshell/v0.1.12/how-it-works/sandboxes/runtimes.md), [v0.1.12 gateways](https://docs.nvidia.com/openshell/v0.1.12/how-it-works/gateways/configuration.md)
