"""Apply policy overlays to a running sandbox, or revert them.

  exoshell policy apply -s NAME OVERLAY ...           add overlays to the live policy
  exoshell policy apply -s NAME --revert              restore the creation-time policy
  exoshell policy apply -s NAME --revert OVERLAY ...  restore it, then add overlays
  exoshell policy apply -s NAME --dry-run OVERLAY ... show the result only

An overlay is a bare name looked up in the `policy-overlays` data directories
(the .yaml suffix is optional), or a path containing a slash or starting with
a dot. Its only root key is `network_policies`. Each entry replaces the live
entry of the same name as a whole; entries with distinct names compose.

Only `network_policies` changes. The other sections always come from the live
policy, because the supervisor adds filesystem paths at startup and OpenShell
rejects a policy that removes them.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import yaml

from exoshell import paths


class PolicyError(ValueError):
    """A concise, user-actionable policy composition error."""


class DuplicateKeyError(ValueError):
    """Raised by the YAML loader instead of silently overwriting a key."""


class StrictLoader(yaml.SafeLoader):
    """Safe YAML loader that rejects duplicate mapping keys at every depth."""


def construct_mapping(
    loader: StrictLoader, node: yaml.nodes.MappingNode, deep: bool = False
) -> dict:
    loader.flatten_mapping(node)
    mapping = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        try:
            duplicate = key in mapping
        except TypeError as error:
            raise DuplicateKeyError(f"mapping key {key!r} is not a scalar") from error
        if duplicate:
            raise DuplicateKeyError(f"duplicate YAML key {key!r}")
        mapping[key] = loader.construct_object(value_node, deep=deep)
    return mapping


StrictLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG,
    construct_mapping,
)


# ---------------------------------------------------------------------------
# YAML loading and structural validation
# ---------------------------------------------------------------------------


def load_yaml(path: Path) -> Any:
    """Load YAML safely, reporting duplicate and syntax errors with their file."""
    try:
        with path.open(encoding="utf-8") as stream:
            # StrictLoader inherits SafeLoader and rejects duplicate keys.
            return yaml.load(stream, Loader=StrictLoader)  # noqa: S506
    except OSError as error:
        raise PolicyError(f"cannot read {path}: {error.strerror or error}") from error
    except DuplicateKeyError as error:
        raise PolicyError(f"{path}: {error}") from error
    except yaml.YAMLError as error:
        detail = getattr(error, "problem", None) or error
        raise PolicyError(f"cannot parse YAML {path}: {detail}") from error


def validate_network_policies(
    document: Any, source: str, *, overlay: bool
) -> dict[str, dict[str, Any]]:
    """Validate the small, stable structure needed to compose policy entries."""
    if not isinstance(document, dict):
        raise PolicyError(f"{source}: document root must be a mapping")

    if overlay and set(document) != {"network_policies"}:
        raise PolicyError(
            f"{source}: document root must contain exactly 'network_policies'"
        )
    if "network_policies" not in document:
        raise PolicyError(f"{source}: missing 'network_policies'")

    policies = document["network_policies"]
    if not isinstance(policies, dict):
        raise PolicyError(f"{source}: 'network_policies' must be a mapping")

    for key, entry in policies.items():
        field = f"{source}: network_policies.{key!r}"
        if not isinstance(key, str):
            raise PolicyError(f"{source}: network_policies keys must be strings")
        if key.startswith("_"):
            raise PolicyError(f"{field}: reserved policy keys cannot start with '_'")
        if not isinstance(entry, dict):
            raise PolicyError(f"{field}: policy entry must be a mapping")
        for name in ("endpoints", "binaries"):
            if name in entry and not isinstance(entry[name], list):
                raise PolicyError(f"{field}.{name}: must be a list")
        for index, endpoint in enumerate(entry.get("endpoints", [])):
            if not isinstance(endpoint, dict):
                raise PolicyError(f"{field}.endpoints[{index}]: must be a mapping")

    return policies


def load_overlay(path: Path) -> dict[str, dict[str, Any]]:
    """Load one strictly-shaped overlay file."""
    return validate_network_policies(load_yaml(path), str(path), overlay=True)


def load_base_network_policies(path: Path) -> dict[str, dict[str, Any]]:
    """Load the network portion of a full policy file used by --base-file."""
    return validate_network_policies(load_yaml(path), str(path), overlay=False)


# ---------------------------------------------------------------------------
# Overlay resolution and composition
# ---------------------------------------------------------------------------


def resolve_overlay(name: str) -> Path:
    """Resolve a bare overlay name or an explicit path to an absolute Path."""
    path = Path(name)
    if "/" in name or name.startswith("."):
        if not path.is_file():
            raise PolicyError(f"overlay not found: {name}")
        return path.resolve()

    filename = name if name.endswith(".yaml") else f"{name}.yaml"
    candidate = paths.find_resource("policy-overlays", filename)
    if candidate is None:
        raise PolicyError(f"overlay not found: {name}")
    return candidate.resolve()


def resolve_overlays(names: list[str]) -> list[Path]:
    """Resolve all requested overlays in command-line order."""
    return [resolve_overlay(name) for name in names]


def compose_network_policies(
    base: dict[str, dict[str, Any]],
    overlays: list[tuple[Path, dict[str, dict[str, Any]]]],
) -> dict[str, dict[str, Any]]:
    """Replace colliding entries wholesale while composing distinct policy keys."""
    seen_keys: dict[str, Path] = {}
    composed = dict(base)
    for path, policies in overlays:
        for key, entry in policies.items():
            if key in seen_keys:
                raise PolicyError(
                    f"network_policies key {key!r} appears in both "
                    f"{seen_keys[key]} and {path}"
                )
            seen_keys[key] = path
            composed[key] = entry
    return composed


# ---------------------------------------------------------------------------
# Local invariants
# ---------------------------------------------------------------------------


def effective_ports(endpoint: dict[str, Any], field: str) -> list[int]:
    """Mirror OpenShell's port precedence for the GraphQL selector identity."""
    if "ports" in endpoint:
        ports = endpoint["ports"]
        if not isinstance(ports, list) or not all(type(port) is int for port in ports):
            raise PolicyError(f"{field}.ports: must be a list of integers")
        if ports:
            return [port for port in ports if port > 0]

    port = endpoint.get("port", 0)
    if type(port) is not int:
        raise PolicyError(f"{field}.port: must be an integer")
    return [port] if port > 0 else []


def validate_invariants(network_policies: dict[str, dict[str, Any]]) -> None:
    """Reject two GraphQL endpoints for one target, which `policy lint` accepts.

    OpenShell intersects them, so the narrower one silently wins (ADR-0001).
    """
    graphql_selectors: dict[tuple[str, int, str], str] = {}
    for key, entry in network_policies.items():
        for index, endpoint in enumerate(entry.get("endpoints", [])):
            field = f"network_policies.{key}.endpoints[{index}]"
            if endpoint.get("protocol") != "graphql":
                continue

            host = endpoint.get("host", "")
            path = endpoint.get("path", "")
            if not isinstance(host, str):
                raise PolicyError(f"{field}.host: must be a string")
            if not isinstance(path, str):
                raise PolicyError(f"{field}.path: must be a string")
            for port in effective_ports(endpoint, field):
                selector = (host, port, path)
                previous = graphql_selectors.get(selector)
                if previous is not None:
                    raise PolicyError(
                        f"duplicate GraphQL selector host={host!r} port={port} path={path!r} "
                        f"in {previous} and {field}"
                    )
                graphql_selectors[selector] = field


# ---------------------------------------------------------------------------
# Diff and OpenShell execution
# ---------------------------------------------------------------------------


def summarise_diff(before: dict[str, Any], after: dict[str, Any]) -> list[str]:
    """Return a short list of changed network_policies keys."""
    lines = []
    for key in sorted(set(before) | set(after)):
        if key not in before:
            lines.append(f"  + {key}")
        elif key not in after:
            lines.append(f"  - {key}")
        elif before[key] != after[key]:
            lines.append(f"  ~ {key} (changed)")
    return lines or ["  (no network_policies changes)"]


def _openshell(*arguments: str) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(  # noqa: S603
            ["openshell", *arguments],  # noqa: S607
            check=False,
            capture_output=True,
            text=True,
        )
    except FileNotFoundError as error:
        raise PolicyError(
            "'openshell' CLI not found; run this on the gateway host."
        ) from error


def get_policy(sandbox: str, *options: str) -> dict[str, Any]:
    """Fetch a sandbox policy without the rules its providers add."""
    result = _openshell("policy", "get", sandbox, *options, "--base", "-o", "json")
    if result.returncode != 0:
        raise PolicyError(f"openshell policy get failed:\n{result.stderr.strip()}")
    try:
        policy = json.loads(result.stdout)["policy"]
    except (json.JSONDecodeError, KeyError, TypeError) as error:
        raise PolicyError("openshell policy get returned invalid JSON") from error
    if not isinstance(policy, dict):
        raise PolicyError("openshell policy get returned a non-mapping policy")
    return policy


def get_creation_network_policies(sandbox: str) -> dict[str, dict[str, Any]]:
    """The network policies the sandbox started with: its first policy revision."""
    try:
        return validate_network_policies(
            get_policy(sandbox, "--rev", "1"), "policy revision 1", overlay=False
        )
    except PolicyError as error:
        raise PolicyError(
            f"cannot read the creation-time policy: {error}; supply --base-file PATH"
        ) from error


def lint_policy(path: Path) -> None:
    result = _openshell("policy", "lint", str(path))
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        raise PolicyError(f"openshell policy lint rejected the result:\n{detail}")


def set_policy(path: Path, sandbox: str, *, wait: bool, timeout: int) -> int:
    """Hand the policy to OpenShell, showing its output; return its exit status."""
    command = ["openshell", "policy", "set", sandbox, "--policy", str(path)]
    if wait:
        command += ["--wait", "--timeout", str(timeout)]
    return subprocess.run(command, check=False).returncode  # noqa: S603


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="exoshell policy apply",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("overlays", nargs="*", metavar="OVERLAY")
    parser.add_argument("-s", "--sandbox", required=True, metavar="NAME")
    parser.add_argument(
        "--revert",
        action="store_true",
        help="start from the policy the sandbox was created with",
    )
    parser.add_argument(
        "-b",
        "--base-file",
        type=Path,
        metavar="PATH",
        help="with --revert, start from this policy file instead",
    )
    parser.add_argument(
        "-n", "--dry-run", action="store_true", help="print the policy, change nothing"
    )
    parser.add_argument(
        "--print", action="store_true", dest="print_yaml", help="also print the policy"
    )
    parser.add_argument(
        "--no-wait", action="store_true", help="do not wait until the policy is active"
    )
    parser.add_argument(
        "--timeout", type=int, default=60, metavar="N", help="seconds to wait"
    )
    return parser


def _apply(args: argparse.Namespace) -> int:
    live_policy = get_policy(args.sandbox)
    live_network = validate_network_policies(live_policy, "live policy", overlay=False)
    if not args.revert:
        base = live_network
    elif args.base_file is not None:
        base = load_base_network_policies(args.base_file.expanduser())
    else:
        base = get_creation_network_policies(args.sandbox)

    overlays = [(path, load_overlay(path)) for path in resolve_overlays(args.overlays)]
    composed = compose_network_policies(base, overlays)
    validate_invariants(composed)
    for path, policies in overlays:
        print(f"Overlay: {path.name} ({', '.join(policies)})", file=sys.stderr)
    print("network_policies changes:", file=sys.stderr)
    for line in summarise_diff(live_network, composed):
        print(line, file=sys.stderr)

    text = yaml.safe_dump(
        {**live_policy, "network_policies": composed}, sort_keys=False
    )
    with tempfile.TemporaryDirectory(prefix="exoshell-policy-") as directory:
        path = Path(directory) / "policy.yaml"
        path.write_text(text, encoding="utf-8")
        lint_policy(path)
        if args.print_yaml or args.dry_run:
            print(text)
        if args.dry_run:
            print("(dry run - not applied)", file=sys.stderr)
            return 0
        status = set_policy(
            path, args.sandbox, wait=not args.no_wait, timeout=args.timeout
        )
    if status == 0:
        print(f"Policy applied to sandbox '{args.sandbox}'.", file=sys.stderr)
    return status


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.base_file is not None and not args.revert:
        parser.error("--base-file needs --revert")
    if not args.overlays and not args.revert:
        parser.error("name an overlay or use --revert")
    try:
        return _apply(args)
    except PolicyError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
