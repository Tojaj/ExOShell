"""Check that the host is ready to run ExOShell.

Reports Python, Podman and its API socket, OpenShell (version and gateway), the
sandbox image, a retired image left in the configuration, the gateway's
user-namespace mapping, provider status, and
whether an upgrade left the image or provider profiles out of date. Exits 1 if
any check fails; warnings do not change the status.
"""

from __future__ import annotations

import argparse
import os
import re
import socket
import subprocess
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from exoshell import (
    __version__,
    compat,
    gateway_config,
    images,
    launcher,
    paths,
    state,
)

OK, WARN, FAIL = "ok", "warn", "FAIL"


@dataclass(frozen=True)
class Check:
    status: str
    name: str
    detail: str
    hint: str = ""


def _run(command: list[str]) -> subprocess.CompletedProcess[str] | None:
    try:
        return subprocess.run(  # noqa: S603
            command, capture_output=True, text=True, check=False, timeout=30
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return None


def check_python() -> Check:
    version = ".".join(map(str, sys.version_info[:3]))
    wanted = ".".join(map(str, compat.MIN_PYTHON))
    if sys.version_info[:2] >= compat.MIN_PYTHON:
        return Check(OK, "python", version)
    return Check(FAIL, "python", f"{version}; ExOShell needs {wanted} or newer")


def check_podman() -> Check:
    result = _run(["podman", "--version"])
    if result is None or result.returncode:
        return Check(FAIL, "podman", "not found", "install rootless Podman")
    return Check(OK, "podman", result.stdout.strip())


def _default_sockets() -> list[Path]:
    """Where the gateway looks when no socket is configured."""
    runtime = os.environ.get("XDG_RUNTIME_DIR", "")
    found = [Path(runtime) / "podman/podman.sock"] if runtime else []
    found.append(Path(f"/run/user/{os.getuid()}/podman/podman.sock"))
    found.append(Path.home() / ".local/share/containers/podman/machine/podman.sock")
    return list(dict.fromkeys(found))


def _connect_error(path: Path) -> str | None:
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(5)
        try:
            client.connect(str(path))
        except OSError as error:
            return error.strerror or str(error)
    return None


def check_podman_socket() -> Check:
    """Connect to the API socket the gateway uses; the Podman CLI needs none."""
    try:
        setting = gateway_config.read_setting("socket_path")
    except (OSError, ValueError):
        setting = gateway_config.PodmanSetting(None, ())
    explicit = os.environ.get("OPENSHELL_PODMAN_SOCKET") or setting.value
    candidates = [Path(explicit)] if explicit else _default_sockets()
    failures = []
    for path in candidates:
        error = _connect_error(path)
        if error is None:
            return Check(OK, "podman socket", str(path))
        failures.append(f"{path}: {error}")
    if explicit:
        hint = "start the service behind that socket, or fix the configured path"
    else:
        hint = (
            "run `systemctl --user enable --now podman.socket` and "
            "`systemctl --user restart podman.socket`"
        )
    # Without a local gateway config, the gateway may run on another host.
    status = FAIL if explicit or setting.sources else WARN
    return Check(status, "podman socket", failures[0], hint)


def check_openshell() -> Check:
    result = _run(["openshell", "--version"])
    if result is None or result.returncode:
        return Check(
            FAIL, "openshell", "not found", "see docs/get-started.md to install it"
        )
    found = re.search(r"\d+\.\d+\.\d+", result.stdout)
    version = found.group(0) if found else result.stdout.strip()
    if version != compat.TARGET_OPENSHELL:
        return Check(
            WARN,
            "openshell",
            f"{version}; this ExOShell targets {compat.TARGET_OPENSHELL}",
            "follow the upgrade guide in docs/reference",
        )
    return Check(OK, "openshell", version)


def check_gateway() -> Check:
    result = _run(["openshell", "status"])
    if result is None:
        return Check(WARN, "gateway", "openshell not available")
    if result.returncode:
        return Check(
            FAIL,
            "gateway",
            "openshell status failed",
            "start or authenticate the gateway",
        )
    return Check(OK, "gateway", "reachable")


def check_image() -> Check:
    image = images.default_image()
    result = _run(["podman", "image", "exists", image])
    if result is None:
        return Check(WARN, "image", "podman not available")
    if result.returncode:
        return Check(
            WARN,
            "image",
            f"{image} is not pulled yet (the gateway pulls it on first launch)",
            "run `exoshell image pull`",
        )
    label = _run(
        [
            "podman",
            "image",
            "inspect",
            "--format",
            f'{{{{ index .Config.Labels "{images.UID_LABEL}" }}}}',
            image,
        ]
    )
    uid = label.stdout.strip() if label is not None and not label.returncode else ""
    if uid != str(images.SANDBOX_UID):
        return Check(
            FAIL,
            "image",
            f"{image} has sandbox UID {uid or 'unlabelled'}, "
            f"expected {images.SANDBOX_UID}",
            "run `exoshell image pull`",
        )
    return Check(OK, "image", f"{image} (sandbox {images.SANDBOX_UID})")


def check_configured_image() -> list[Check]:
    """Warn when the configuration the launcher would load names a retired image.

    Reports nothing otherwise; a custom image is the user's own to maintain.
    """
    try:
        path = launcher.discover_config(None, cwd=Path.cwd())
        if path is None:
            return []
        image = launcher.load_config(path, required=True).get("image")
    except (OSError, launcher.LauncherError):
        return [
            Check(
                WARN,
                "configured image",
                "could not read the launcher configuration",
                "run `exoshell agent --verbose` to see why",
            )
        ]
    if image is None or not images.is_retired_image(image):
        return []
    return [
        Check(
            WARN,
            "configured image",
            f"{image} is retired and can no longer be built",
            f"remove the `image` line from {path}",
        )
    ]


def check_userns() -> Check:
    want = images.gateway_userns()
    hint = f'set [openshell.drivers.podman] userns = "{want}" and restart the gateway'
    try:
        setting = gateway_config.read_userns()
    except (OSError, ValueError):
        return Check(WARN, "gateway userns", "could not read gateway config", hint)
    if not setting.sources:
        return Check(
            WARN, "gateway userns", "no gateway config on this host to check", hint
        )
    if not gateway_config.same_userns(setting.value, want):
        found = setting.value if setting.value is not None else "unset"
        return Check(
            WARN,
            "gateway userns",
            f"{found}; project files will not be writable with the default image",
            hint,
        )
    return Check(OK, "gateway userns", want)


def check_stamp() -> list[Check]:
    stamp = state.read()
    checks = []
    for key, (what, command) in state.LABELS.items():
        label = f"{what} setup"
        recorded = stamp.get(key)
        if recorded is None:
            checks.append(Check(WARN, label, "never recorded", f"run `{command}`"))
        elif recorded != __version__:
            checks.append(
                Check(
                    WARN,
                    label,
                    f"last done with {recorded}, now {__version__}",
                    f"run `{command}` (or `exoshell update`)",
                )
            )
        else:
            checks.append(Check(OK, label, f"up to date for {__version__}"))
    return checks


def check_providers() -> Check:
    from exoshell.providers import definitions, status
    from exoshell.providers.gateway import Gateway, GatewayError

    try:
        defs = definitions.load_profiles()
        current = status.build_status(Gateway(), defs)
    except (definitions.DefinitionError, GatewayError):
        return Check(WARN, "providers", "could not read provider status")
    summary = current.summary()
    if summary:
        return Check(
            WARN,
            "providers",
            summary,
            "run `exoshell providers` to see what to fix",
        )
    return Check(OK, "providers", "nothing to fix")


def check_data() -> Check:
    existing = [str(d) for d in paths.data_dirs() if d.is_dir()]
    return Check(OK, "data dirs", ", ".join(existing) or "none found")


def run_checks() -> list[Check]:
    steps: list[Callable[[], Check | list[Check]]] = [
        check_python,
        check_podman,
        check_podman_socket,
        check_openshell,
        check_gateway,
        check_image,
        check_configured_image,
        check_userns,
        check_providers,
        check_stamp,
        check_data,
    ]
    checks: list[Check] = []
    for step in steps:
        outcome = step()
        checks.extend(outcome if isinstance(outcome, list) else [outcome])
    return checks


def build_parser() -> argparse.ArgumentParser:
    return argparse.ArgumentParser(prog="exoshell doctor", description=__doc__)


def main(argv: Sequence[str] | None = None) -> int:
    build_parser().parse_args(argv)
    print(f"exoshell {__version__}")
    checks = run_checks()
    width = max(len(c.name) for c in checks)
    for check in checks:
        line = f"[{check.status:>4}] {check.name:<{width}}  {check.detail}"
        print(line)
        if check.hint and check.status != OK:
            print(f"       {'':<{width}}  -> {check.hint}")
    failures = [c for c in checks if c.status == FAIL]
    warnings = [c for c in checks if c.status == WARN]
    print(f"{len(failures)} failed, {len(warnings)} warnings")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
