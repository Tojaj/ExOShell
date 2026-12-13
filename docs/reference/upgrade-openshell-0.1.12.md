# Upgrade ExOShell to OpenShell v0.1.12

ExOShell targets OpenShell **0.1.12** exclusively. v0.1.5 support is dropped.
This guide covers the breaking changes since v0.1.5 that require ExOShell
operator action. The [v0.1.5 guide](upgrade-openshell-0.1.5.md) remains for
history only; do not mix its Podman CA key with the new canonical key without
reading the transition note below.

Upstream SHAs (exact): v0.1.5 `bdb956f2cd65a635f1294fccf1d138d263bf650f`,
v0.1.12 `2b9b535669d7348d109ca3193a8114eb30d53435`.
Versioned docs: `https://docs.nvidia.com/openshell/v0.1.12/` vs `.../v0.1.5/`.
Repository moved `NVIDIA/OpenShell` → `ai-openshell/openshell`; install from
`raw.githubusercontent.com/ai-openshell/openshell/main/install.sh`.
Gateway defaults and Helm now point at `quay.io/ai-openshell`.

## Prepare the host

Preserve gateway config, credential storage, keys, and old images until
acceptance passes. Finish active sessions before restarting; disposable runtime
state is not preserved.

Upgrade CLI, gateway, driver binaries (`compute-driver-podman`), and
supervisor/sandbox runtime images together to 0.1.12, then restart the gateway:

```bash
openshell --version  # expect 0.1.12
openshell status
openshell-gateway config preflight
```

Lockstep is required: v0.1.6 changed the sandbox→supervisor control connection,
v0.1.11 runs Podman/Docker/VM through separate driver binaries, and v0.1.11 SSH
verifies host keys every connection. Old/new mixes are rejected; retained
pre-upgrade sandboxes must be recreated. Stopping the gateway now stops its
sandboxes via the driver.

Since v0.1.12, `gateway.d/*.toml` next to `--config` auto-merges over
`gateway.toml`. If that directory is absent there is nothing to audit.
Otherwise audit it before restarting; `openshell-gateway config preflight`
reports the merged result. Set `OPENSHELL_GATEWAY_CONFIG_DIR=` or
`--config-dir ""` to disable drop-ins for a strict single file.

Since v0.1.6, gateways refuse to start without OIDC, mTLS user/operator auth,
or gateway JWTs. For trusted local development only, set
`allow_unauthenticated_users = true` under `[openshell.gateway.auth]`.

Since v0.1.11, move custom `driver_dir` to `[openshell.gateway]`; remove any
`gateway_port` or `guest_tls_ca` from `[openshell.drivers.*]` (rejected).
`allow_driver_config`, `enable_bind_mounts`, `userns = "keep-id"`, and
`resource_admission.enabled = false` are unchanged. Regenerate saved SSH config
and custom proxy commands (`sandbox connect --editor`, fresh
`sandbox ssh-config`); restart pre-upgrade `openshell`/`term` processes.

## CA trust to the new canonical key

Skip this section if sandboxes do not need a private CA. Otherwise set the
new canonical key (v0.1.7+), keeping the old Podman key only as fallback
during transition:

```toml
[openshell.supervisor.network]
additional_ca_bundle = "/etc/openshell/tls/additional-ca.pem"
```

Stage the PEM before restart; unreadable or certificate-free bundles prevent
gateway startup. v0.1.12 driver JSON rejects the old Podman-table key (trust is
staged globally and delivered via `Configure`/argv). See
[private CA](../customize/images.md#private-ca-for-inspected-podman-https-egress)
and [ADR-0050](https://github.com/Tojaj/ExOShell/blob/main/adrs/adr0050-target-openshell-0-1-12.md).

## Update profiles (placement hardening) and launch fresh sandboxes

v0.1.8 enforces static credential placement: `auth_style` selects the request
location, other style fields are ignored. Without placement metadata, static
credentials resolve only in `Authorization` (or via explicit body/WebSocket
rewrite). `x-api-key`, query, and path slots need explicit declarations.
ExOShell bearer profiles (`authorization`) and `header` profiles (`x-api-key`)
already declare placement; verify with lint on the 0.1.12 gateway:

```bash
openshell provider profile lint -f provider-profiles/provider-codex-cli.yaml
openshell policy lint policies/policy.yaml
```

For imported profiles, use the resource-version update procedure
(`export` → carry `resource_version` → `update`), not create-only import.
Editing example YAML alone does not update the gateway catalog; upgrade the
gateway before the supervisor for non-`Authorization` placements.
`scripts/update-provider-profiles.sh` refreshes only `description`,
`endpoints`, and `binaries` — credential/`auth_style` changes need manual
export, edit, and update. `lint -f` on an already-imported ID reports
`already exists`; that is expected and tolerated by the script, not a
placement failure. After rotating a provider credential, launch a fresh
sandbox — retained sandboxes keep their creation-time placeholders.

Tavily is verified on 0.1.12: Bearer in `Authorization` returns `200` on
`POST /search` and `/extract` with no `credential_endpoint_mismatch`, so no
`request_body_credential_rewrite` change is needed.

Verified absent in the ExOShell baseline — no action unless customizing:

- REST returns `403` for HTTP upgrade in enforce+audit — use
  `protocol: websocket` with handshake/message rules; `websocket_credential_rewrite`
  requires a WebSocket endpoint.
- Filesystem policy paths through symlinks in writable workspaces fail launch
  even `best_effort` — use target paths (launcher already resolves symlinks).
- Wildcards no longer cover private IP literals alone — add exact endpoints or
  `allowed_ips` for RFC1918/private-CA hosts; downstream `my-policies/` audit
  is post-migration follow-up.
- `^` in token-endpoint paths is rejected; none exists in ExOShell profiles.
- `firewall_rule.name` now names the allowing/denying policy (`-` when
  none/multiple); use `unmapped.matched_policies` plus
  `firewall_rule.version`/`active_generation` for correlation.

Build the workload and local-identity layers with `./build.sh` (community
`base` `ghcr.io/nvidia/openshell-community/sandboxes/base:latest` is frozen by
community retirement; see ADR-0050 base investigation: probe
`quay.io/ai-openshell` successor → digest-pin current base → worst case own
Fedora-minimal base). Launch fresh sandboxes with the updated policy.

## Update launcher configuration and docs

No launcher code change is required: it does not pass `--gateway`/`--workspace`
(0.1.12 `--gw`/`--ws` aliases are docs-only; single-gateway retained),
does not use SSH, and keeps default `sandbox create` retry (60s mutation-lock
retry + same-name wait; `--no-create-retry` only for fail-fast CI).
`--label`/`--annotation`/`--driver-config-json` remain valid; verify on 0.1.12.

## Acceptance on the gateway host

- `openshell --version` = 0.1.12, `status` authenticated, `openshell-gateway config preflight` clean.
- `python3 -m unittest discover -s tests -v` passes in the checkout.
- `policy lint` passes offline; `provider profile lint -f` passes for
  unimported profiles and reports expected `already exists` for imported ones.
- `policy get <sandbox> --full` shows one GraphQL per host; no
  `credential_endpoint_mismatch` in `openshell logs --tail --source sandbox`.
- Inference smokes per backend (unknown + valid same/foreign placeholders,
  no secret printing); `gh`/`glab` auth + `git ls-remote` over HTTPS (after
  rotation, test in a fresh sandbox).
- Overlay apply/revert incl. unannotated `--base-file` case; `--no-policy`
  delegates explicitly.
- Identity (`sandbox`, `/sandbox`, `/workspace`), skills/instructions imports +
  markers, `--no-share`, `--keep` vs default cleanup, recreate → history absent.
- If a private CA is used: inspected public + private-CA HTTPS with verification on.

## Other release notes

- OCSF native 1.8.0 only; attribution via `resources[] type=sandbox` /
  `unmapped.sandbox_id`; Process Activity aids troubleshooting. No ExOShell
  collector maintained.
- Python SDK from `ai-openshell/sdk-python` (PyPI `openshell`), Go SDK at
  `github.com/ai-openshell/sdk-go`, TS at `@ai-openshell/sdk`. Launcher uses
  CLI only; doc links only.
- K8s/Helm-only (shared supervisor, service routing defaults, resources,
  read-only rootfs, warm pools, SPIFFE, Entra), Docker persistent `/sandbox`,
  workspace secrets, SPIRE, discovery RBAC, service auth, OTLP, GitHub App
  tokens, OAuth `client_basic`/`resource`, `path_template /**`: deferred
  (not on Podman single-host path).
- `suspend`/`resume` deferred: capability-gated, Podman support unproven —
  test on 0.1.12 before documenting for `--keep` debugging.
- `python3-openshell` RPM no longer built; use PyPI/`uv`.

Sources:
[v0.1.6](https://github.com/NVIDIA/OpenShell/releases/tag/v0.1.6),
[v0.1.7](https://github.com/NVIDIA/OpenShell/releases/tag/v0.1.7),
[v0.1.8](https://github.com/NVIDIA/OpenShell/releases/tag/v0.1.8),
[v0.1.9](https://github.com/NVIDIA/OpenShell/releases/tag/v0.1.9),
[v0.1.10](https://github.com/NVIDIA/OpenShell/releases/tag/v0.1.10),
[v0.1.11](https://github.com/NVIDIA/OpenShell/releases/tag/v0.1.11),
[v0.1.12](https://github.com/NVIDIA/OpenShell/releases/tag/v0.1.12),
[placement #4886](https://github.com/NVIDIA/OpenShell/pull/4886),
[CA #3292](https://github.com/NVIDIA/OpenShell/pull/3292),
[driver split #5914](https://github.com/NVIDIA/OpenShell/pull/5914),
[drop-ins #5489](https://github.com/NVIDIA/OpenShell/pull/5489),
[v0.1.12 profiles](https://docs.nvidia.com/openshell/v0.1.12/how-it-works/providers/profiles.md),
[v0.1.12 schema](https://docs.nvidia.com/openshell/v0.1.12/how-it-works/policies/schema.md),
[v0.1.12 runtimes](https://docs.nvidia.com/openshell/v0.1.12/how-it-works/sandboxes/runtimes.md),
[v0.1.12 gateways](https://docs.nvidia.com/openshell/v0.1.12/how-it-works/gateways/configuration.md).
