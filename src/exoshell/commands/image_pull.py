"""Pull the published sandbox image the launcher uses by default.

The published base image runs as `sandbox` with a fixed UID and GID. A gateway
with `userns = "keep-id:uid=1000,gid=1000"` maps your host user onto that
account, so no local image build is needed (ADR-0070). Pull again after
upgrading ExOShell, or on development versions to follow the `main` tag.

  exoshell image pull                 # the default image for this version
  exoshell image pull --image IMAGE
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from collections.abc import Sequence

from exoshell import images, state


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


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    image = args.image or images.default_image()
    status = podman(["pull", image])
    if status == 0 and image == images.default_image():
        state.record(state.IMAGE_KEY)
    return status


if __name__ == "__main__":
    raise SystemExit(main())
