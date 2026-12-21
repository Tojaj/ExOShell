# Local user image (legacy)

Not needed with the recommended gateway setting
`userns = "keep-id:uid=1000,gid=1000"`, which maps the host user onto the
published image's `sandbox` account at runtime (ADR-0070). This layer is kept
for one transition release for gateways that still use bare `userns = "keep-id"`;
select it with `image = "localhost/exoshell-local:latest"`.

This thin, machine-local layer changes the community `sandbox` account to the
current host UID/GID. That lets a rootless Podman sandbox write files in the
host share without putting personal identity values in committed Dockerfiles.

Build it with `exoshell image build`, which layers it over the published base
image (`ghcr.io/tojaj/exoshell-base`). From a checkout, `exoshell image build
--from-checkout` (or `./build.sh`) builds the base image from
`sandboxes/exoshell-base` first.

The default result is `localhost/exoshell-local:latest`. To layer over another
image or choose a different local tag:

```bash
exoshell image build \
  --base-image localhost/example-derived:latest \
  --tag example-local
```
