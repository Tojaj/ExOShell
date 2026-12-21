"""Build a local image whose `sandbox` user has your host UID and GID.

Not needed with the recommended gateway setting
`userns = "keep-id:uid=1000,gid=1000"`: the launcher then uses the published
image directly (ADR-0070). Build this layer only for a gateway that keeps bare
`userns = "keep-id"`, and select it with `image = "localhost/exoshell-local:latest"`
in your configuration or `--image`. It is kept for one transition release.

  exoshell image build                        # layer over the published base
  exoshell image build --from-checkout        # build the base from this checkout
  exoshell image build --base-image IMAGE --tag TAG
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

from exoshell import images, paths


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="exoshell image build",
        description="Build the legacy local ownership image (bare keep-id gateways).",
    )
    parser.add_argument(
        "--base-image",
        help=f"image to layer over (default: {images.base_image()})",
    )
    parser.add_argument(
        "--tag",
        default=images.LOCAL_IMAGE,
        help=f"name of the resulting image (default: {images.LOCAL_IMAGE})",
    )
    parser.add_argument(
        "--from-checkout",
        action="store_true",
        help="first build the base image from sandboxes/exoshell-base in a "
        "source checkout, and layer over that",
    )
    return parser


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    return build_parser().parse_args(argv)


def podman(arguments: list[str]) -> int:
    try:
        return subprocess.run(["podman", *arguments], check=False).returncode  # noqa: S603, S607
    except FileNotFoundError:
        print("error: podman is required to build images", file=sys.stderr)
        return 127


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    context = paths.find_dir("sandboxes", "local-user")
    if context is None:
        print("error: local-user image context not found", file=sys.stderr)
        return 1
    base = args.base_image or images.base_image()
    if args.from_checkout:
        base_context = paths.BUNDLED_ROOT / "sandboxes" / "exoshell-base"
        if not paths.is_source_checkout() or not base_context.is_dir():
            print("error: --from-checkout needs a source checkout", file=sys.stderr)
            return 1
        base = args.base_image or images.CHECKOUT_BASE_IMAGE
        status = podman(["build", "--tag", base, str(base_context)])
        if status:
            return status
    build = ["build"]
    if not base.startswith("localhost/"):
        # Published tags such as :main move, so fetch a newer one if present.
        build.append("--pull=newer")
    build += [
        "--build-arg",
        f"BASE_IMAGE={base}",
        "--build-arg",
        f"USER_UID={os.getuid()}",
        "--build-arg",
        f"USER_GID={os.getgid()}",
        "--tag",
        args.tag,
        str(Path(context)),
    ]
    return podman(build)


if __name__ == "__main__":
    raise SystemExit(main())
