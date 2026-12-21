"""Names of the published base image and the local ownership image."""

from __future__ import annotations

from exoshell import __version__

REGISTRY_IMAGE = "ghcr.io/tojaj/exoshell-base"
LOCAL_IMAGE = "localhost/exoshell-local:latest"
CHECKOUT_BASE_IMAGE = "localhost/exoshell-base:latest"

# Fixed `sandbox` identity in the base image (ADR-0070). The gateway maps the
# host user onto it with `userns = "keep-id:uid=1000,gid=1000"`. Keep in step
# with the SANDBOX_UID/SANDBOX_GID build arguments in sandboxes/exoshell-base.
SANDBOX_UID = 1000
SANDBOX_GID = 1000
UID_LABEL = "exoshell.sandbox-uid"
GID_LABEL = "exoshell.sandbox-gid"


def base_image_tag(version: str = __version__) -> str:
    """Return the ghcr tag matching a package version.

    Development builds follow the ``main`` image; releases use their version.
    """
    return "main" if ".dev" in version or "+" in version else version


def base_image(version: str = __version__) -> str:
    return f"{REGISTRY_IMAGE}:{base_image_tag(version)}"
