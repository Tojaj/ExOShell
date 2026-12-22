---
name: bump-exoshell-base-versions
description: Check and interactively update the pinned CLI versions and base image in the ExOShell base Dockerfile, and the actionlint, gitleaks and Grype pins used by CI. Use for version reviews or bump requests for sandboxes/exoshell-base or those CI tools.
---

# Bump ExOShell base versions

Follow [ADR 0011](../../../adrs/adr0011-pin-sandbox-cli-versions.md):
present release choices before editing pins. Do not infer an
upgrade from a failed lookup or failed asset check.

Run the checker, which is read-only without `--set`, from the repository root:

```bash
python3 .agents/skills/bump-exoshell-base-versions/scripts/check_versions.py
```

When running inside an OpenShell sandbox, the checker needs HTTPS access to
the upstreams (npmjs, GitHub/GitLab APIs, nodejs.org, nvcr.io, and friends).
Attach the matching opt-in registry providers — for example,
`exoshell-ghcr-registry-ro` lets the checker validate the `uv` source image on
GHCR — or run the checker on the host.

Use `--lag 1` or `--lag 2` when the user wants a cooling-off window. The
checker reports every version ARG in
`sandboxes/exoshell-base/Dockerfile`, including `GH_VERSION` and
`NODE_VERSION`, plus a `BASE_IMAGE` row with the current date tag, the
newest dated tag, and its manifest digest. Each row shows pin, stable
candidate, release date when available, source, and errors. Claude Code
uses only the native `stable` channel; lagged releases are unavailable.
The `oc` candidate stays in the pinned minor stream and newer streams
appear in the note. The Node candidate stays on the pinned major line
and newer majors appear in the note. `NPM_VERSION` works the same way; before
moving to a newer major, check that it supports the pinned Node. The Python
candidate stays on the pinned minor line and is the newest build that the pinned
`uv` can install, so update `UV_VERSION` first, then run the checker again. A candidate older than the pin is
for information only; never downgrade automatically.

The report also covers `ACTIONLINT_VERSION` and `GITLEAKS_VERSION`. They are not
in the image: `.github/workflows/ci.yaml` pins the release binary and its
checksum, and `.pre-commit-config.yaml` pins the same version by commit
([ADR 0075](../../../adrs/adr0075-faster-ci-without-caches.md)). `--set` updates
both files together.

`GRYPE_VERSION` is the image scanner, pinned with its checksum in
`.github/workflows/image.yaml`
([ADR 0082](../../../adrs/adr0082-verifiable-base-image.md)). After an update, the
image workflow of the pull request runs the new version; check its scan summary.

For `BASE_IMAGE`: if a newer dated tag is selected, update the tag first,
rebuild and smoke-test, then digest-pin `ARG BASE_IMAGE` to the reported
digest and rebuild again. If the tag is already current, digest-pin only,
after a green build and smoke test. Immediately before pinning, re-run the
checker to confirm the digest has not moved, and verify the post-pin rebuild
actually ran (build output or image creation time) — running a stale local
tag proves nothing. Never float `:latest` or `24.04`.

Show the report and ask which pins the user wants changed. Ask
separately before moving `oc` to another minor stream. If a source or
install asset cannot be verified, explain the failure and resolve it
before suggesting that pin for an update. Update only the selected pins, in
one command that writes each version (every declaration of it) and the
checksums or image digest that belong to it:

```bash
python3 .agents/skills/bump-exoshell-base-versions/scripts/check_versions.py \
  --set GH_VERSION=X.Y.Z --set UV_VERSION=X.Y.Z
```

Never edit a checksum by hand to make a build pass. If the command says that
upstream changed the checksum of a version that is already pinned, or a build
fails its checksum, stop and tell the user: a published release should not
change ([ADR 0074](../../../adrs/adr0074-pin-download-checksums.md)).
Preserve installer commands, executable paths, and version checks. For OpenCode, confirm its native
executable still matches the policy paths in
[ADR 0011](../../../adrs/adr0011-pin-sandbox-cli-versions.md).

After a lint tool update, run `pre-commit run --all-files` and
`pre-commit run gitleaks-checkout --all-files --hook-stage manual`. The new
version may report new findings. No image build is needed.

After Dockerfile edits, review the diff and confirm every `ARG` line is
consistent with `grep -n '^ARG ' sandboxes/exoshell-base/Dockerfile`
(duplicate declarations included). Build with
`podman build -t exoshell-base sandboxes/exoshell-base`, then
smoke-test as the image's default `sandbox` user — never
`--user root`, which masks ownership bugs — with an overridden
entrypoint and `set -e` so a failed CLI fails the check, for each
changed CLI:

```bash
podman run --rm --entrypoint /bin/bash exoshell-base -c 'set -e; uv --version; gh --version; node --version'
```

`--user root` or `HOME=/tmp` runs only isolate a failure; they
are not passes.
On failure, inspect ownership with
`find /sandbox -maxdepth 3 ! -user sandbox` (as root), then fix
in a separate commit or branch, or document explicit acceptance
— never silently drop a failed check. If Podman is unavailable
in the sandbox, report the limitation and the checks completed.
