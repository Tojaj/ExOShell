"""Names of the published base image and the fixed sandbox IDs."""

from __future__ import annotations

from exoshell import __version__

REGISTRY_IMAGE = "ghcr.io/tojaj/exoshell-base"
SOURCE_REPOSITORY = "Tojaj/ExOShell"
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


def signer(version: str = __version__) -> tuple[str, str]:
    """The workflow file and Git ref that publish the image of this version."""
    tag = base_image_tag(version)
    if tag == "main":
        return "image.yaml", "refs/heads/main"
    return "release.yaml", f"refs/tags/v{tag}"


def default_image(version: str = __version__) -> str:
    """The image the launcher uses by default: the published base (ADR-0070)."""
    return base_image(version)


def gateway_userns() -> str:
    """The gateway ``userns`` value that maps the host user onto ``sandbox``."""
    return f"keep-id:uid={SANDBOX_UID},gid={SANDBOX_GID}"
