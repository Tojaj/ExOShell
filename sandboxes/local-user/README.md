# Local user image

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
