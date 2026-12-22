"""Pull the published sandbox image the launcher uses by default.

The published base image runs as `sandbox` with a fixed UID and GID. A gateway
with `userns = "keep-id:uid=1000,gid=1000"` maps your host user onto that
account, so no local image build is needed (ADR-0070). Pull again after
upgrading ExOShell, or on development versions to follow the `main` tag.

After pulling the default image, `gh attestation verify` checks that this project's
publishing workflow built it from `main` or from the release tag (ADR-0082). The check
needs the GitHub CLI but no login. Without `gh` it is skipped with a warning; skip it
on purpose with --no-verify.

  exoshell image pull                 # the default image for this version
  exoshell image pull --no-verify
  exoshell image pull --image IMAGE
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from collections.abc import Sequence
from typing import Any

from exoshell import images, state


class VerificationError(Exception):
    """Why the provenance of an image could not be confirmed."""


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="exoshell image pull", description="Pull the published sandbox image."
    )
    parser.add_argument(
        "--image",
        help=f"image to pull (default: {images.default_image()})",
    )
    parser.add_argument(
        "--no-verify",
        action="store_true",
        help="do not check who built the default image",
    )
    return parser


def podman(arguments: list[str]) -> int:
    try:
        return subprocess.run(["podman", *arguments], check=False).returncode  # noqa: S603, S607
    except FileNotFoundError:
        print("error: podman is required to pull images", file=sys.stderr)
        return 127


def fetch_attestations(digest: str) -> list[Any]:
    """Get the signed bundles for an image from GitHub's public API, without a login.

    The answer needs no trust: gh checks the signatures. An empty list means that
    GitHub has none for this image.
    """
    url = (
        f"https://api.github.com/repos/{images.SOURCE_REPOSITORY}/attestations/{digest}"
    )
    request = urllib.request.Request(
        url, headers={"Accept": "application/vnd.github+json", "User-Agent": "exoshell"}
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as reply:  # noqa: S310
            data = json.load(reply)
        return [item["bundle"] for item in data["attestations"]]
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return []
        raise VerificationError(f"GitHub answered {error}") from error
    except OSError as error:
        raise VerificationError(f"cannot reach GitHub: {error}") from error
    except (KeyError, TypeError, ValueError) as error:
        raise VerificationError("GitHub's answer has an unknown format") from error


def verify_default_image() -> str:
    """Check who built the pulled default image and return a description of it."""
    # Both commands get fixed arguments and the digest Podman reports.
    inspected = subprocess.run(  # noqa: S603
        [  # noqa: S607
            "podman",
            "image",
            "inspect",
            "--format",
            "{{.Digest}}",
            images.default_image(),
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    digest = inspected.stdout.strip()
    if inspected.returncode or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
        raise VerificationError("Podman did not report the digest of the image")
    bundles = fetch_attestations(digest)
    if not bundles:
        raise VerificationError(f"GitHub has no build record for {digest}")
    workflow, ref = images.signer()
    repository = images.SOURCE_REPOSITORY
    with tempfile.NamedTemporaryFile("w", suffix=".jsonl", encoding="utf-8") as file:
        file.writelines(json.dumps(bundle) + "\n" for bundle in bundles)
        file.flush()
        # With --bundle, gh needs no login and ignores an expired one.
        result = subprocess.run(  # noqa: S603
            [  # noqa: S607
                "gh",
                "attestation",
                "verify",
                f"oci://{images.REGISTRY_IMAGE}@{digest}",
                f"--bundle={file.name}",
                f"--repo={repository}",
                f"--signer-workflow={repository}/.github/workflows/{workflow}",
                f"--source-ref={ref}",
                "--deny-self-hosted-runners",
            ],
            check=False,
            capture_output=True,
            text=True,
        )
    if result.returncode:
        raise VerificationError(f"gh reported: {result.stderr.strip()}")
    return f"{workflow} built {digest} from {ref}"


def check_default_image() -> bool:
    """Report the result of the provenance check; False means do not use the image."""
    if shutil.which("gh") is None:
        print(
            "warning: did not check who built the image, because the GitHub CLI (gh) "
            "is not installed. Install it (no login needed), or pass --no-verify to "
            "skip the check",
            file=sys.stderr,
        )
        return True
    try:
        print(f"Verified: {verify_default_image()}")
    except VerificationError as error:
        print(
            f"error: the image was pulled, but the check of who built it failed.\n"
            f"  {error}\n"
            "If this is a network or gh problem, try again, or pass --no-verify to "
            "accept the image unchecked. Otherwise do not use the image; see "
            "docs/reference/troubleshooting.md",
            file=sys.stderr,
        )
        return False
    return True


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    image = args.image or images.default_image()
    status = podman(["pull", image])
    if status == 0 and image == images.default_image():
        if not args.no_verify and not check_default_image():
            return 1
        state.record(state.IMAGE_KEY)
    return status


if __name__ == "__main__":
    raise SystemExit(main())
