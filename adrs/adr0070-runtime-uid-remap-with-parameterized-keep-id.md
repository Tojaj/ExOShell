---
status: accepted
date: 2026-12-21
topics:
  - sandbox-image
  - identity
  - packaging
---

# 70. Map the host user onto a pinned `sandbox` UID at runtime

> Amended by [ADR-0076](adr0076-drop-pre-release-compatibility.md): uninstall no
> longer removes `exoshell-local` images. The mapping has shipped, but no result of
> the Fedora acceptance check below is recorded.

## Context

[ADR-0015](adr0015-host-uid-remap-not-keep-id.md) keeps a machine-local image
layer that renumbers `sandbox` to the host UID/GID, so a rootless Podman
workload can write the bind-mounted host share. Bare `userns = "keep-id"` keeps
host numbers but does not map the host user onto `sandbox`. ADR-0015 left
parameterized `keep-id:uid=<image-uid>,gid=<image-gid>` open until verified.
[ADR-0063](adr0063-published-base-image-and-image-build-command.md) then made
`exoshell image build` build that layer on each machine, and noted it could go
if issue #64 found a runtime remap.

What OpenShell 0.1.12 offers (from the `v0.1.12` source of
`openshell-driver-podman`):

- **Gateway `userns`.** Accepts `auto`, `host`, `keep-id[:params]`, `no-map`,
  and `private` with `uidmap`/`gidmap`. The value is passed to Podman unchanged
  as the workload container's user namespace (`nsmode` plus `value`). It is
  gateway-wide; there is no per-sandbox override.
- **Per-sandbox `driver_config`** (`allow_driver_config`). Accepts only
  `cdi_devices` and `mounts`. Bind mounts take `read_only` and `selinux_label`
  (`z`/`Z`); there is no `idmap` or `U` option, so idmapped bind mounts are not
  available.
- **Workload identity.** The policy's `run_as_user` is resolved against the
  pinned image's `/etc/passwd`; a numeric UID is accepted. The trusted
  supervisor runs in a separate container in the caller's namespace
  (`userns = host`) and does not see user mounts.

Options:

1. **Parameterized `keep-id`.** Pin `sandbox` to a fixed UID/GID in the
   published base image and set `userns = "keep-id:uid=N,gid=N"` on the
   gateway. Podman maps the host user to container `N`; everything else maps
   into the subordinate range.
2. **Numeric `run_as_user` with bare `keep-id`.** Run the workload as the host
   UID. The host share becomes writable, but `/sandbox` (home, `.venv`, agent
   state) stays owned by the image UID and is not writable, and the policy would
   carry a personal ID, which [ADR-0014](adr0014-portable-launcher-and-image-identity.md)
   forbids.
3. **`private` with explicit `uidmap`/`gidmap`.** Can express the same mapping
   but needs host- and subuid-specific ranges in gateway config; it is a
   harder-to-write version of option 1.
4. **Idmapped bind mounts.** Not exposed by the 0.1.12 driver.
5. **Keep the local layer** (ADR-0015, ADR-0063).

Verification on rootless Podman 4.9.3 (Ubuntu 24.04, host user 1001, image
`sandbox` pinned to 999, host directory bind-mounted at `/workspace`):

| `--userns` | Workload | Share owner seen inside | Share write | `/sandbox` write | Host owner of new file |
|---|---|---|---|---|---|
| `keep-id` | 999 | 1001 | denied | ok | — |
| `keep-id:uid=999,gid=999` | 999 | 999 (`sandbox`) | ok | ok | 1001 |

A named volume at `/sandbox` (how OpenShell provides the managed workspace)
behaved the same: writable, and new files are owned by the host user on the
host. This was plain Podman, not a full OpenShell gateway, and not on an
SELinux host.

## Decision

We will replace the local ownership layer with option 1 once it passes the
acceptance check below on an OpenShell 0.1.12 gateway on Fedora:

- The published base image will create `sandbox` with a fixed UID and GID
  (proposed `1000:1000`, OpenShell's own default sandbox identity, removing
  Noble's `ubuntu` account as the local layer does today) instead of
  `useradd -r`, and record them in image labels.
- The documented gateway setting will become
  `userns = "keep-id:uid=1000,gid=1000"`.
- The launcher's default image will become the published base image, and
  `exoshell image build` and `sandboxes/local-user` will be removed outright.
  No release of ExOShell had shipped when this was decided, so there is no
  installed base to keep a second setup for.

The commands from [ADR-0064](adr0064-version-stamp-doctor-and-update.md) and
[ADR-0065](adr0065-uninstall-and-shell-completion.md) change with it:

- `exoshell update`: the image step will pull the published image for the
  running version instead of rebuilding `exoshell-local`, and tell users whose
  gateway still has bare `keep-id` to change the `userns` setting.
- `exoshell doctor`: the image check will look for the published image, not
  `localhost/exoshell-local:latest`. A new check will compare the gateway's
  `userns` with the image's UID label when the gateway configuration is
  readable on this host, and warn when they differ or when the configuration
  cannot be read.
- Version stamp: `image_version` will record the version whose image was
  pulled, and the launcher notice will say to pull rather than rebuild.
- Release workflow ([ADR-0067](adr0067-release-workflow-and-versioning.md)):
  its `image` job already publishes `X.Y.Z` and `latest`, so every release has
  the image this decision makes the default. The job will also check that
  `sandbox` has the pinned UID and GID and that the image carries the UID label
  before it pushes.
- `exoshell uninstall`: already removes ghcr base images; the
  `exoshell-local` and checkout image entries stay, so old images can still be
  cleaned up.
- Launcher: the default `image` setting and the missing-image message move to
  the published image; a `localhost/` image configured by the user keeps the
  existing `podman image exists` check.
- Docs: get-started (gateway `userns`, no build step), the upgrade guide (one
  migration step for the gateway setting), troubleshooting (a share that is not
  writable means the gateway `userns` and image UID differ), and
  [ADR-0063](adr0063-published-base-image-and-image-build-command.md) and
  [ADR-0015](adr0015-host-uid-remap-not-keep-id.md), which become superseded.

Acceptance check: a sandbox from the published image, with a host share on a
Fedora host with SELinux enforcing, can create, edit, and delete files in the
share and in `/sandbox`; new files are owned by the host user on the host; and
the existing workspace and git identity flows pass.

## Consequences

- Installs need no image build and no Dockerfile: Podman pulls the published
  image. This removes the local build step that ADR-0063 added.
- The mapping is gateway-wide. Every image used on that gateway must have its
  workload user at the pinned UID. Derived images from `exoshell-base` inherit
  it; foreign images with another UID see the share as owned by an unmapped
  ID. Changing the pinned UID is a breaking change for gateway configuration.
- The policy keeps `run_as_user: sandbox`; ADR-0014's portable identity
  holds, and its local image identity check (`podman image exists` for
  `localhost/` images) no longer applies to the default image. The launcher
  cannot read gateway configuration, so a mismatch shows as a permission error;
  `exoshell doctor` should compare the image label with the gateway setting
  where it can, and troubleshooting docs should name the symptom.
- `keep-id` is for rootless Podman. Under rootful Podman it maps root onto
  `sandbox`, so share files would be created as root; rootful gateways are
  not supported for writable shares, as today.
- SELinux is unaffected: bind mounts keep the `z` label, which is independent
  of UID mapping. This is still to be confirmed on Fedora.
- Users who chose bare `keep-id` must update gateway configuration when they
  move to the published image; upgrade notes must say so.
- If the acceptance check fails, ADR-0063's `exoshell image build` stays, and
  this ADR records why.

## References

- [ADR-0015: host UID remap](adr0015-host-uid-remap-not-keep-id.md)
- [ADR-0063: published base image and image build command](adr0063-published-base-image-and-image-build-command.md)
- Local user image: `sandboxes/local-user/Dockerfile` (removed)
- [Base image user creation](../sandboxes/exoshell-base/Dockerfile)
- [Doctor](../src/exoshell/commands/doctor.py), [update](../src/exoshell/commands/update.py), [uninstall](../src/exoshell/commands/uninstall.py)
- [OpenShell v0.1.12 Podman driver config (`userns`)](https://github.com/NVIDIA/OpenShell/blob/v0.1.12/crates/openshell-driver-podman/src/config.rs)
- [OpenShell v0.1.12 Podman container spec](https://github.com/NVIDIA/OpenShell/blob/v0.1.12/crates/openshell-driver-podman/src/container.rs)
- [Podman `--userns=keep-id`](https://docs.podman.io/en/latest/markdown/podman-run.1.html#userns-mode)
- [Issue #64](https://github.com/Tojaj/ExOShell/issues/64)
