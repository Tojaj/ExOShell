#!/usr/bin/env python3
"""Check a built base image's `sandbox` identity and readable configuration.

  scripts/check-image-identity.py [--engine docker|podman] IMAGE

The gateway maps the host user onto `sandbox` with
`userns = "keep-id:uid=N,gid=N"` (ADR-0070), so the image must create
`sandbox` with exactly the IDs in exoshell.images and label them.

The image's configuration must also be readable by `sandbox`: newer BuildKit
gives the parent directories that `COPY --chmod=0644` creates that same mode,
which hides everything below them.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from exoshell import images

READABLE = (
    "/etc/codex/config.toml",
    "/etc/claude-code/CLAUDE.md",
    "/etc/exoshell/claude-atlassian.json",
    "/etc/exoshell/instructions/openshell-sandbox.md",
    "/etc/exoshell/instructions-import-v1",
    "/etc/exoshell/skills-import-v1",
    "/usr/local/lib/exoshell/render-agent-instructions.py",
)


def output(command: list[str]) -> str:
    # The engine and image come from the caller; no shell is involved.
    return subprocess.run(  # noqa: S603
        command, check=True, capture_output=True, text=True
    ).stdout.strip()


def problems(engine: str, image: str) -> list[str]:
    expected = {
        "uid": str(images.SANDBOX_UID),
        "gid": str(images.SANDBOX_GID),
    }
    found = {
        "uid": output(
            [engine, "run", "--rm", "--entrypoint", "id", image, "-u", "sandbox"]
        ),
        "gid": output(
            [engine, "run", "--rm", "--entrypoint", "id", image, "-g", "sandbox"]
        ),
    }
    labels = {"uid": images.UID_LABEL, "gid": images.GID_LABEL}
    result = []
    for key, want in expected.items():
        if found[key] != want:
            result.append(f"sandbox {key} is {found[key]}, expected {want}")
        label = output(
            [
                engine,
                "image",
                "inspect",
                "--format",
                f'{{{{ index .Config.Labels "{labels[key]}" }}}}',
                image,
            ]
        )
        if label != want:
            result.append(f"label {labels[key]} is {label!r}, expected {want}")
    script = 'for f; do test -r "$f" || echo "$f"; done'
    unreadable = output(
        [
            engine,
            "run",
            "--rm",
            "--user",
            "sandbox",
            "--entrypoint",
            "sh",
            image,
            "-c",
            script,
            "sh",
            *READABLE,
        ]
    )
    result += [f"sandbox cannot read {path}" for path in unreadable.splitlines()]
    return result


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--engine", default="docker", choices=["docker", "podman"])
    parser.add_argument("image")
    args = parser.parse_args(argv)
    found = problems(args.engine, args.image)
    for problem in found:
        print(f"error: {problem}", file=sys.stderr)
    if found:
        return 1
    print(
        f"ok: sandbox is {images.SANDBOX_UID}:{images.SANDBOX_GID} and labelled; configuration is readable"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
