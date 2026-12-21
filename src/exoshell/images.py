"""Names of the published base image and the local ownership image."""

from __future__ import annotations

from exoshell import __version__

REGISTRY_IMAGE = "ghcr.io/tojaj/exoshell-base"
LOCAL_IMAGE = "localhost/exoshell-local:latest"
CHECKOUT_BASE_IMAGE = "localhost/exoshell-base:latest"


def base_image_tag(version: str = __version__) -> str:
    """Return the ghcr tag matching a package version.

    Development builds follow the ``main`` image; releases use their version.
    """
    return "main" if ".dev" in version or "+" in version else version


def base_image(version: str = __version__) -> str:
    return f"{REGISTRY_IMAGE}:{base_image_tag(version)}"
