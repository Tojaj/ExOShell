"""Pull the published sandbox image the launcher uses by default.

The published base image runs as `sandbox` with a fixed UID and GID. A gateway
with `userns = "keep-id:uid=1000,gid=1000"` maps your host user onto that
account, so no local image build is needed (ADR-0070). Pull again after
upgrading ExOShell, or on development versions to follow the `main` tag.

After pulling the default image, `gh attestation verify` checks that this project's
publishing workflow built it from `main` or from the release tag (ADR-0082). The check
is skipped with a warning when the GitHub CLI is missing or not signed in.

  exoshell image pull                 # the default image for this version
  exoshell image pull --image IMAGE
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from collections.abc import Sequence

from exoshell import images, state

# The exit code of gh when a command needs a login.
GH_NOT_SIGNED_IN = 4


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="exoshell image pull", description="Pull the published sandbox image."
    )
    parser.add_argument(
        "--image",
        help=f"image to pull (default: {images.default_image()})",
    )
    return parser


def podman(arguments: list[str]) -> int:
    try:
        return subprocess.run(["podman", *arguments], check=False).returncode  # noqa: S603, S607
    except FileNotFoundError:
        print("error: podman is required to pull images", file=sys.stderr)
        return 127


def verify_default_image() -> bool:
    """Check the provenance of the pulled default image; False means do not use it."""
    image = images.default_image()
    # Both commands get fixed arguments and the digest Podman reports.
    inspected = subprocess.run(  # noqa: S603
        ["podman", "image", "inspect", "--format", "{{.Digest}}", image],  # noqa: S607
        check=False,
        capture_output=True,
        text=True,
    )
    digest = inspected.stdout.strip()
    if inspected.returncode or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
        print(f"error: cannot read the digest of {image}", file=sys.stderr)
        return False
    workflow, ref = images.signer()
    repository = images.SOURCE_REPOSITORY
    command = [
        "gh",
        "attestation",
        "verify",
        f"oci://{images.REGISTRY_IMAGE}@{digest}",
        f"--repo={repository}",
        f"--signer-workflow={repository}/.github/workflows/{workflow}",
        f"--source-ref={ref}",
        "--deny-self-hosted-runners",
    ]
    try:
        result = subprocess.run(  # noqa: S603
            command, check=False, capture_output=True, text=True
        )
    except FileNotFoundError:
        reason = "the GitHub CLI (gh) is not installed"
    else:
        if result.returncode == 0:
            print(f"Verified: {workflow} built {digest} from {ref}")
            return True
        if result.returncode != GH_NOT_SIGNED_IN:
            print(result.stderr.strip(), file=sys.stderr)
            print(
                f"error: could not verify who built {image} ({digest}). Do not use it "
                "unless the message above explains why, such as a network problem",
                file=sys.stderr,
            )
            return False
        reason = "the GitHub CLI is not signed in; run `gh auth login`"
    print(f"warning: the image's provenance was not checked: {reason}", file=sys.stderr)
    return True


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    image = args.image or images.default_image()
    status = podman(["pull", image])
    if status == 0 and image == images.default_image():
        if not verify_default_image():
            return 1
        state.record(state.IMAGE_KEY)
    return status


if __name__ == "__main__":
    raise SystemExit(main())
