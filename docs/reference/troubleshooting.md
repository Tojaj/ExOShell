# Troubleshooting

Run the checks below on the gateway host, in order. Each step rules out one
layer before moving to the next. The symptom sections afterwards refer back to
these steps instead of repeating commands.

!!! tip "Start with `exoshell doctor`"
    `exoshell doctor` runs most of these checks for you and names the fix for
    each failure.

## Health check in order

### 1. Gateway reachable?

```bash
openshell status
```

`status` reports the CLI/gateway version, gateway reachability, and
authentication in one call. If it fails, fix gateway connectivity and auth
before investigating sandboxes or policies.

### 2. Gateway config valid?

```bash
openshell-gateway config preflight
```

This validates the merged gateway configuration: `~/.config/openshell/gateway.toml`
plus the auto-merged `gateway.d/*.toml` drop-ins next to `--config` (since
v0.1.12). Audit that directory when the merged result surprises you; set
`OPENSHELL_GATEWAY_CONFIG_DIR=` or `--config-dir ""` for a strict single file.

Restart the gateway through your installation's normal service management
after changing settings:

```bash
systemctl --user restart openshell-gateway  # Linux (systemd)
brew services restart openshell  # macOS (Homebrew)
```

Stopping the gateway stops its sandboxes via the
driver, so finish active sessions first.

### 3. Launcher selection correct?

```bash
exoshell agent --verbose /path/to/project
```

The runner reports the absolute selected config path, or that built-in defaults
are in use, followed by the effective launcher settings on stderr. These values
include CLI overrides, the composed provider list, and resolved host and
container paths. See [launcher configuration](../guide/configuration.md) for
discovery rules.

### 4. Retained sandbox triage

For a retained sandbox (for example one launched with `--keep`):

```bash
openshell sandbox list --selector managed-by=exoshell
openshell sandbox get <sandbox-name> -o json
openshell logs <sandbox-name> --tail --source sandbox
openshell policy get <sandbox-name> --full
```

`list` finds the sandbox, `get` shows its recorded metadata, `logs` shows firewall and credential decisions
such as `credential_endpoint_mismatch`, and `policy get --full` shows the
effective policy.

### 5. Offline validation before restart

```bash
openshell policy lint policies/policy.yaml
openshell provider profile lint -f provider-profiles/provider-codex-cli.yaml
```

Lint catches `auth_style` and placement, `allow-encoded-slash`, symlink,
IP-literal, and `^` errors before a gateway restart. Lint each changed profile
file; for an already-imported profile, an `already exists` report from
`lint -f` is expected and is not a placement failure. See
[custom policies](../customize/policies.md) and
[provider lifecycle](../integrations/index.md#provider-lifecycle).

## The check of who built the image failed

`exoshell image pull` downloads the image's build record from GitHub and checks it with
`gh attestation verify`. No GitHub login is needed. The second line of the error names
the cause:

- `cannot reach GitHub`, or HTTP error 403 or 429 (rate limit): run the command again
  later.
- `unknown flag`: update the GitHub CLI.
- No build record, or `gh` expected a different workflow or branch: do not use the
  image. Pull again, and if it still fails, report it through the
  [security policy](https://github.com/Tojaj/ExOShell/blob/main/SECURITY.md).

To use the image without the check, pass `--no-verify` to `exoshell image pull` or
`exoshell update`. See
[ADR-0082](https://github.com/Tojaj/ExOShell/blob/main/adrs/adr0082-verifiable-base-image.md).

## No policy selected or configuration not found

Pass `--policy builtin:policy` (the shipped baseline), or set `policy` in the
selected TOML file. The launcher does not discover configuration beside itself
or inside the positional project unless that is also the caller's current
directory. Use `--config PATH` to select it explicitly. Confirm with step 3
above.

`--no-policy` delegates to OpenShell, which may choose an environment or image
policy. See [configuration](../guide/configuration.md).

## Sandbox create cannot reach the Podman socket

`exoshell agent` fails with `connection error: .../podman/podman.sock: No such
file or directory`, while `podman` commands and `openshell status` still work.
The gateway needs Podman's API socket. Enable it, and restart it in case the
unit is active but its socket file is gone:

```bash
systemctl --user enable --now podman.socket
systemctl --user restart podman.socket
```

If you set `socket_path` under `[openshell.drivers.podman]` or
`OPENSHELL_PODMAN_SOCKET` for the gateway, check that path instead.
`exoshell doctor` tries to connect to the socket.

The error may end with `cleanup after failed create remains pending`. The
gateway keeps the failed sandbox marked as deleting and removes it once Podman
answers again, which can take a few minutes. If `openshell sandbox list` still
shows it after that, run `openshell sandbox delete <name>`.

## Image unavailable or project not writable

Run `exoshell doctor` on the gateway host. A project that the sandbox cannot
write means the gateway's `userns` does not map your user onto the image's
`sandbox` account: set `userns = "keep-id:uid=1000,gid=1000"` under
`[openshell.drivers.podman]` and restart the gateway. Inside the sandbox,
`stat -c %u /workspace` should then print `1000`. Run `exoshell image pull` if
the image is missing or predates the fixed UID. If your configuration still
selects `localhost/exoshell-local:latest`, see the
[upgrade guide](../guide/upgrade.md#moving-off-the-local-image).

Inside the sandbox, `id -un` should report `sandbox`, and the selected project
should be below `/workspace`. See [image customization](../customize/images.md).

## A file moved into the project is inaccessible on SELinux

A file moved or renamed into a mounted project can retain its old SELinux label.
On the **host**, from the project directory, run:

```bash
chcon --reference=. path/to/file
```

If unsure, compare host-side `ls -ldZ .` and `ls -lZ path/to/file`.
Changing Unix permissions does not repair a label mismatch.

## Package downloads or requests are denied

Attach the appropriate [registry provider](../integrations/registries.md).
Having npm or uv installed does not grant registry access. Explicit `--provider`
options replace the full configured list, so include the inference provider too.

For other failures, use step 4 to check the destination, resolved binary,
method, and path against the effective policy. A `credential_endpoint_mismatch`
must be resolved in the owning provider profile for an intended recipient;
widening user policy alone does not widen the credential binding. Use step 5 to
lint the policy and profiles before changing them.

See [custom policies](../customize/policies.md) and
[provider lifecycle](../integrations/index.md#provider-lifecycle).

## Inference fails after changing a provider

Start a fresh session so it receives the current provider placeholders and
startup configuration. Use step 1 to verify the CLI, gateway, supervisor, and
driver versions match (0.1.12 lockstep; v0.1.6 changed the sandbox control
direction).
Do not attach providers exporting the same credential variable together. See
[inference providers](../integrations/inference.md) for backend-specific checks.
Since v0.1.8, `auth_style` selects credential placement: header credentials
resolve only in the declared header, query only in the declared parameter, path
only in the `{credential}` slot. Without placement metadata, static credentials
resolve only in `Authorization` or via explicit body/WebSocket rewrite.

## SSH troubleshooting fails after gateway upgrade

Since v0.1.11, clients verify the sandbox SSH host key every connection.
Regenerate custom proxy commands and saved SSH config (`sandbox connect
--editor`, fresh `sandbox ssh-config`), restart pre-upgrade `openshell`/`openshell
term` processes, and upgrade the gateway before expecting fingerprints.
`OPENSHELL_SSH_REQUIRE_HOST_KEY=0` is a temporary diagnosed opt-out only.

## Sandbox create takes longer or reports mutation locks

Since v0.1.11, `sandbox create` retries 60s on mutation lock and waits out
same-name cleanup (~70s vs 10s fail-fast). This is expected; pass
`--no-create-retry` only when fail-fast is required for CI.

## Histories or credentials disappeared after exit

This is the default lifecycle: agent state belongs to the disposable container.
Mounted project edits survive. Use `--keep` for investigation, then triage with
step 4 and delete the sandbox afterward; see
[sessions and credentials](../guide/sessions.md).
