#!/usr/bin/env python3
"""Check the pinned base image tools and CI tools for newer releases.

The check is read-only. --set PIN=VERSION edits the pins instead: it writes the version
and, for direct downloads, the checksums the project publishes (ADR-0074). Lint tools
are pinned in ci.yaml and .pre-commit-config.yaml, which change together (ADR-0075).
The Grype image scanner is pinned in image.yaml (ADR-0082).
"""

import argparse
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[4]
DOCKERFILE = ROOT / "sandboxes/exoshell-base/Dockerfile"
CI_WORKFLOW = ROOT / ".github/workflows/ci.yaml"
IMAGE_WORKFLOW = ROOT / ".github/workflows/image.yaml"
PRE_COMMIT_CONFIG = ROOT / ".pre-commit-config.yaml"
BASE_PIN = "BASE_IMAGE"
# The uv release pinned in the Dockerfile installs Python, from the builds it lists here.
UV_PYTHON_BUILDS = "https://raw.githubusercontent.com/astral-sh/uv/{uv}/crates/uv-python-managed/download-metadata.json"
NODE_DIST_INDEX = "https://nodejs.org/dist/index.json"
CLAUDE_BASE = "https://storage.googleapis.com/claude-code-dist-86c565f3-f756-42ad-8dfa-d59b1c096819/claude-code-releases"
NPM = {
    "GWS_VERSION": "@googleworkspace/cli",
    "CODEX_VERSION": "@openai/codex",
    "OPENCODE_VERSION": "@opencode/cli",
    "OPENCODE_DOUBLE_CTRL_C_VERSION": "opencode-v2-double-ctrl-c",
    "AST_GREP_VERSION": "@ast-grep/cli",
    "NPM_VERSION": "npm",
}
GITHUB = {
    "UV_VERSION": (
        "astral-sh/uv",
        ("uv-x86_64-unknown-linux-gnu.tar.gz", "uv-aarch64-unknown-linux-gnu.tar.gz"),
    ),
    "GH_VERSION": (
        "cli/cli",
        ("gh_{v}_linux_amd64.deb", "gh_{v}_linux_arm64.deb"),
    ),
    "ORAS_VERSION": (
        "oras-project/oras",
        ("oras_{v}_linux_amd64.tar.gz", "oras_{v}_linux_arm64.tar.gz"),
    ),
    "YQ_VERSION": ("mikefarah/yq", ("yq_linux_amd64", "yq_linux_arm64")),
    "TKN_VERSION": (
        "tektoncd/cli",
        ("tkn_{v}_Linux_x86_64.tar.gz", "tkn_{v}_Linux_aarch64.tar.gz"),
    ),
    "ACTIONLINT_VERSION": (
        "rhysd/actionlint",
        ("actionlint_{v}_linux_amd64.tar.gz", "actionlint_{v}_checksums.txt"),
    ),
    "GITLEAKS_VERSION": (
        "gitleaks/gitleaks",
        ("gitleaks_{v}_linux_x64.tar.gz", "gitleaks_{v}_checksums.txt"),
    ),
    "GRYPE_VERSION": (
        "anchore/grype",
        ("grype_{v}_linux_amd64.tar.gz", "grype_{v}_checksums.txt"),
    ),
}
# Release binary and checksum list per tool, as named in GITHUB. CI runs on amd64.
LINT_PINS = ("ACTIONLINT_VERSION", "GITLEAKS_VERSION")
SCAN_PINS = ("GRYPE_VERSION",)
PINS = tuple(
    dict.fromkeys(
        (
            "UV_VERSION",
            "GWS_VERSION",
            "CODEX_VERSION",
            "CLAUDE_VERSION",
            "OPENCODE_VERSION",
            "OPENCODE_DOUBLE_CTRL_C_VERSION",
            "GLAB_VERSION",
            "OC_VERSION",
            "ORAS_VERSION",
            "YQ_VERSION",
            "TKN_VERSION",
            "PRE_COMMIT_VERSION",
            "PYTEST_VERSION",
            "MYPY_VERSION",
            "TYPES_PYYAML_VERSION",
            "AST_GREP_VERSION",
            "GH_VERSION",
            "NODE_VERSION",
            "NPM_VERSION",
            "PYTHON_VERSION",
        )
    )
)

# Published SHA-256 list for each file the Dockerfile downloads directly:
# (list URL, amd64 file name, arm64 file name). {arch} is the mirror directory.
CHECKSUMS = {
    "NODE_VERSION": (
        "https://nodejs.org/dist/v{v}/SHASUMS256.txt",
        "node-v{v}-linux-x64.tar.gz",
        "node-v{v}-linux-arm64.tar.gz",
    ),
    "GH_VERSION": (
        "https://github.com/cli/cli/releases/download/v{v}/gh_{v}_checksums.txt",
        *GITHUB["GH_VERSION"][1],
    ),
    "GLAB_VERSION": (
        "https://gitlab.com/gitlab-org/cli/-/releases/v{v}/downloads/checksums.txt",
        "glab_{v}_linux_amd64.tar.gz",
        "glab_{v}_linux_arm64.tar.gz",
    ),
    "OC_VERSION": (
        "https://mirror.openshift.com/pub/openshift-v4/{arch}/clients/ocp/{v}/sha256sum.txt",
        "openshift-client-linux-{v}.tar.gz",
        "openshift-client-linux-{v}.tar.gz",
    ),
    "ORAS_VERSION": (
        "https://github.com/oras-project/oras/releases/download/v{v}/oras_{v}_checksums.txt",
        *GITHUB["ORAS_VERSION"][1],
    ),
    "YQ_VERSION": (
        "https://github.com/mikefarah/yq/releases/download/v{v}/checksums",
        *GITHUB["YQ_VERSION"][1],
    ),
    "TKN_VERSION": (
        "https://github.com/tektoncd/cli/releases/download/v{v}/checksums.txt",
        *GITHUB["TKN_VERSION"][1],
    ),
}


Getter = Callable[..., Any]
Roundtrip = Callable[..., tuple[int, dict[str, str], bytes]]
Release = tuple[str, str | None, str]
Row = dict[str, Any]


class AssetError(LookupError):
    def __init__(
        self, message: str, candidate: str, date: str | None, source: str
    ) -> None:
        super().__init__(message)
        self.candidate, self.date, self.source = candidate, date, source


def fetch(
    url: str,
    *,
    method: str = "GET",
    json_data: bool = True,
    headers: dict[str, str] | None = None,
) -> Any:
    request_headers = {
        "User-Agent": "ExOShell-version-checker/1",
        "Accept": "application/json" if json_data else "text/plain",
    }
    request_headers.update(headers or {})
    # The version checks construct HTTPS URLs for the upstream endpoints.
    request = urllib.request.Request(url, method=method, headers=request_headers)  # noqa: S310
    try:
        with urllib.request.urlopen(request, timeout=15) as response:  # noqa: S310
            if method == "HEAD":
                return True
            data = response.read()
    except (urllib.error.URLError, TimeoutError) as exc:
        raise LookupError(f"{url}: {exc}") from exc
    if not json_data:
        return data.decode("utf-8").strip()
    try:
        return json.loads(data)
    except (ValueError, UnicodeError) as exc:
        raise LookupError(f"{url}: invalid JSON: {exc}") from exc


def parse_pins(path: Path = DOCKERFILE) -> dict[str, str]:
    found = dict(
        re.findall(r"^ARG ([A-Z_]+_VERSION)=([^\s#]+)", path.read_text(), re.MULTILINE)
    )
    missing = set(PINS) - found.keys()
    extra = {key for key in found if key.endswith("_VERSION")} - set(PINS)
    if missing or extra:
        raise ValueError(
            f"Dockerfile pin set changed; missing={sorted(missing)}, extra={sorted(extra)}"
        )
    text = path.read_text()
    base_match = re.search(r"^ARG BASE_IMAGE=([^\s#]+)", text, re.MULTILINE)
    if not base_match:
        raise ValueError("Dockerfile BASE_IMAGE pin is missing")
    pins = {key: found[key] for key in PINS}
    pins[BASE_PIN] = base_match.group(1)
    return pins


def parse_workflow_pins(text: str, pins: Sequence[str]) -> dict[str, str]:
    """Read tool versions from the environment variables of a workflow."""
    found = dict(re.findall(r"^ +([A-Z_]+_VERSION): (\S+)$", text, re.MULTILINE))
    missing = set(pins) - found.keys()
    if missing:
        raise ValueError(f"workflow pins are missing: {sorted(missing)}")
    return {pin: found[pin] for pin in pins}


def parse_base_image(reference: str) -> tuple[str, str, str, str | None]:
    """Split a BASE_IMAGE reference into (registry, repo, tag, digest).

    Accepts `registry/repo:tag` with an optional `@sha256:<digest>` suffix.
    """
    digest = None
    if "@" in reference:
        reference, digest = reference.split("@", 1)
    if ":" not in reference or "/" not in reference.split(":")[0]:
        raise ValueError(f"invalid BASE_IMAGE reference: {reference!r}")
    registry, remainder = reference.split("/", 1)
    repo, tag = remainder.rsplit(":", 1)
    return registry, repo, tag, digest


def base_tag_key(tag: str) -> tuple[str, int] | None:
    """Order nvcr date tags (`noble-YYYYMMDD[.N]`) newest first; else None."""
    match = re.fullmatch(r"noble-(\d{8})(?:\.(\d+))?", tag)
    if not match:
        return None
    return (match.group(1), int(match.group(2) or 0))


def version_key(value: str) -> tuple[int, ...] | None:
    value = re.sub(r"^(?:rust-)?v", "", value)
    if not re.fullmatch(r"\d+\.\d+\.\d+", value):
        return None
    return tuple(map(int, value.split(".")))


def stable_versions(versions: Iterable[str]) -> list[str]:
    keyed = {v: key for v in versions if (key := version_key(v)) is not None}
    return sorted(keyed, key=keyed.__getitem__, reverse=True)


def selected(versions: Iterable[str], lag: int) -> str:
    ordered = stable_versions(versions)
    if len(ordered) <= lag:
        raise LookupError(
            f"only {len(ordered)} stable release(s) available; --lag {lag} requires {lag + 1}"
        )
    return ordered[lag]


def require_names(actual: Iterable[str], expected: Iterable[str]) -> None:
    missing = sorted(set(expected) - set(actual))
    if missing:
        raise LookupError("missing release assets: " + ", ".join(missing))


def validate_assets(
    actual: Iterable[str],
    expected: Iterable[str],
    candidate: str,
    date: str | None,
    source: str,
) -> None:
    try:
        require_names(actual, expected)
    except LookupError as exc:
        raise AssetError(str(exc), candidate, date, source) from exc


def npm_release(
    pin: str, lag: int, get: Getter = fetch, major: str | None = None
) -> Release:
    """Check an npm package, optionally only one major line of it."""
    package = NPM[pin]
    url = "https://registry.npmjs.org/" + urllib.parse.quote(package, safe="")
    data = get(url)
    versions = data["versions"]
    latest = data.get("dist-tags", {}).get("latest")
    latest_key = version_key(latest or "")
    if latest_key is None:
        raise LookupError("npm latest dist-tag is unavailable or not a stable version")
    candidate = selected(
        (
            v
            for v in versions
            if (key := version_key(v)) is not None
            and key <= latest_key
            and not versions[v].get("deprecated")
            and major in (None, v.split(".")[0])
        ),
        lag,
    )
    entry = versions[candidate]
    date = data.get("time", {}).get(candidate)
    if pin == "OPENCODE_DOUBLE_CTRL_C_VERSION":
        if not entry.get("dist", {}).get("tarball"):
            raise AssetError(
                "npm package is missing tarball metadata",
                candidate,
                date,
                url,
            )
    elif not entry.get("dist", {}).get("tarball") or not entry.get("bin"):
        raise AssetError(
            "npm package is missing tarball or executable metadata",
            candidate,
            date,
            url,
        )
    optional = entry.get("optionalDependencies", {})
    required = {
        "CODEX_VERSION": ("@openai/codex-linux-x64", "@openai/codex-linux-arm64"),
        "OPENCODE_VERSION": ("@opencode/cli-linux-x64", "@opencode/cli-linux-arm64"),
        "AST_GREP_VERSION": (
            "@ast-grep/cli-linux-x64-gnu",
            "@ast-grep/cli-linux-arm64-gnu",
        ),
    }.get(pin, ())
    validate_assets(optional, required, candidate, date, url)
    return candidate, date, url


def github_release(pin: str, lag: int, get: Getter = fetch) -> Release:
    repo, patterns = GITHUB[pin]
    url = f"https://api.github.com/repos/{repo}/releases?per_page=100"
    releases = get(url)
    stable = {
        re.sub(r"^(?:rust-)?v", "", item["tag_name"]): item
        for item in releases
        if not item.get("draft")
        and not item.get("prerelease")
        and version_key(item["tag_name"]) is not None
    }
    candidate = selected(stable, lag)
    release = stable[candidate]
    date, source = release.get("published_at"), release.get("html_url", url)
    validate_assets(
        (a["name"] for a in release.get("assets", [])),
        (p.format(v=candidate) for p in patterns),
        candidate,
        date,
        source,
    )
    if pin == "UV_VERSION":
        try:
            ghcr_auth_endpoint = "https://ghcr.io/token?service=ghcr.io&scope=repository%3Aastral-sh%2Fuv%3Apull"
            token = get(ghcr_auth_endpoint)["token"]
            image_url = f"https://ghcr.io/v2/astral-sh/uv/manifests/{candidate}"
            manifest = get(
                image_url,
                headers={
                    "Authorization": "Bearer " + token,
                    "Accept": "application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.list.v2+json",
                },
            )
            platforms = {
                (
                    item.get("platform", {}).get("os"),
                    item.get("platform", {}).get("architecture"),
                )
                for item in manifest.get("manifests", [])
            }
            missing = {("linux", "amd64"), ("linux", "arm64")} - platforms
            if missing:
                raise LookupError(
                    f"uv source image missing platforms: {sorted(missing)}"
                )
        except (LookupError, KeyError, TypeError, urllib.error.URLError) as exc:
            raise AssetError(
                f"uv source image validation failed: {exc}", candidate, date, source
            ) from exc
    return candidate, date, source


def claude_release(lag: int, get: Getter = fetch) -> Release:
    if lag:
        raise LookupError(
            "lagged native stable-channel releases are unavailable; use --lag 0"
        )
    url = CLAUDE_BASE + "/stable"
    candidate = get(url, json_data=False).strip()
    if version_key(candidate) is None:
        raise LookupError(f"invalid Claude stable-channel version: {candidate!r}")
    manifest = get(f"{CLAUDE_BASE}/{candidate}/manifest.json")
    if manifest.get("version") != candidate:
        raise LookupError("Claude manifest version does not match stable channel")
    date = manifest.get("buildDate")
    validate_assets(
        manifest.get("platforms", {}),
        ("linux-x64", "linux-arm64"),
        candidate,
        date,
        url,
    )
    return candidate, date, url


def glab_release(lag: int, get: Getter = fetch) -> Release:
    url = "https://gitlab.com/api/v4/projects/34675721/releases?per_page=100"
    releases = get(url)
    stable = {
        item["tag_name"].removeprefix("v"): item
        for item in releases
        if version_key(item["tag_name"]) is not None
    }
    candidate = selected(stable, lag)
    release = stable[candidate]
    names = [a.get("name") for a in release.get("assets", {}).get("links", [])]
    date, source = (
        release.get("released_at"),
        release.get("_links", {}).get("self", url),
    )
    validate_assets(
        names,
        (
            f"glab_{candidate}_linux_amd64.tar.gz",
            f"glab_{candidate}_linux_arm64.tar.gz",
        ),
        candidate,
        date,
        source,
    )
    return candidate, date, source


PYPI = {
    "PRE_COMMIT_VERSION": "pre-commit",
    "PYTEST_VERSION": "pytest",
    "MYPY_VERSION": "mypy",
    "TYPES_PYYAML_VERSION": "types-PyYAML",
}


def pypi_release(lag: int, get: Getter = fetch, package: str = "pre-commit") -> Release:
    url = f"https://pypi.org/pypi/{package}/json"
    data = get(url)
    releases = {
        v: files
        for v, files in data["releases"].items()
        if files and any(not f.get("yanked") for f in files)
    }
    candidate = selected(releases, lag)
    files = [f for f in releases[candidate] if not f.get("yanked")]
    if not any(f.get("packagetype") in ("sdist", "bdist_wheel") for f in files):
        raise LookupError("PyPI release has no installable distribution")
    return (
        candidate,
        min(
            (
                f.get("upload_time_iso_8601")
                for f in files
                if f.get("upload_time_iso_8601")
            ),
            default=None,
        ),
        url,
    )


def oc_release(
    pinned: str, lag: int, get: Getter = fetch
) -> tuple[str, str | None, str, list[str]]:
    stream = ".".join(pinned.split(".")[:2])
    listing_url = (
        "https://api.github.com/repos/openshift/cincinnati-graph-data/contents/channels"
    )
    channels = get(listing_url)
    streams = sorted(
        {
            (int(m.group(1)), int(m.group(2)))
            for item in channels
            if (m := re.fullmatch(r"stable-(\d+)\.(\d+)\.yaml", item.get("name", "")))
        },
        reverse=True,
    )
    if not streams:
        raise LookupError("no stable OpenShift channels found")
    url = f"https://raw.githubusercontent.com/openshift/cincinnati-graph-data/master/channels/stable-{stream}.yaml"
    text = get(url, json_data=False)
    versions = re.findall(r"^\s*-\s*(\d+\.\d+\.\d+)\s*$", text, re.MULTILINE)
    candidate = selected((v for v in versions if v.startswith(stream + ".")), lag)
    # The channel is a release signal; the Dockerfile needs both mirror architectures.
    try:
        for arch in ("x86_64", "aarch64"):
            get(
                f"https://mirror.openshift.com/pub/openshift-v4/{arch}/clients/ocp/{candidate}/openshift-client-linux.tar.gz",
                method="HEAD",
                json_data=False,
            )
    except (LookupError, urllib.error.URLError) as exc:
        raise AssetError(
            f"OpenShift client mirror validation failed: {exc}", candidate, None, url
        ) from exc
    newer = [
        f"{major}.{minor}"
        for major, minor in streams
        if (major, minor) > tuple(map(int, stream.split(".")))
    ]
    return candidate, None, url, newer


def node_release(
    pinned: str, lag: int, get: Getter = fetch
) -> tuple[str, str | None, str, list[str]]:
    """Check the pinned Node major line against the nodejs.org release index."""
    pinned_major = pinned.split(".")[0]
    entries = get(NODE_DIST_INDEX)
    try:
        stable = {
            item["version"].removeprefix("v"): item
            for item in entries
            if isinstance(item, dict)
            and version_key(item.get("version", "")) is not None
            and item["version"].removeprefix("v").split(".")[0] == pinned_major
        }
    except (AttributeError, KeyError, TypeError) as exc:
        raise LookupError(f"{NODE_DIST_INDEX}: unexpected index shape: {exc}") from exc
    candidate = selected(stable, lag)
    date = stable[candidate].get("date")
    source = NODE_DIST_INDEX
    # The Dockerfile installs immutable tarballs, so both arches must exist.
    try:
        for arch in ("x64", "arm64"):
            get(
                f"https://nodejs.org/dist/v{candidate}/node-v{candidate}-linux-{arch}.tar.gz",
                method="HEAD",
                json_data=False,
            )
    except (LookupError, urllib.error.URLError) as exc:
        raise AssetError(
            f"nodejs.org tarball validation failed: {exc}", candidate, date, source
        ) from exc
    majors = sorted(
        {
            item["version"].removeprefix("v").split(".")[0]
            for item in entries
            if isinstance(item, dict)
            and version_key(item.get("version", "")) is not None
        },
        key=int,
    )
    newer = [major for major in majors if int(major) > int(pinned_major)]
    return candidate, date, source, newer


def python_release(
    pinned: str, uv: str, lag: int, get: Getter = fetch
) -> tuple[str, str | None, str, list[str]]:
    """Check the pinned Python minor line against the builds the pinned uv can install."""
    source = UV_PYTHON_BUILDS.format(uv=uv)
    arches: dict[str, set[str]] = {}
    for item in get(source).values():
        if (
            (item["name"], item["os"], item["libc"]) == ("cpython", "linux", "gnu")
            and not item["prerelease"]
            and not item["variant"]
            and not item["arch"]["variant"]
        ):
            version = f"{item['major']}.{item['minor']}.{item['patch']}"
            arches.setdefault(version, set()).add(item["arch"]["family"])
    stream = pinned.rsplit(".", 1)[0]
    candidate = selected((v for v in arches if v.startswith(stream + ".")), lag)
    validate_assets(arches[candidate], ("x86_64", "aarch64"), candidate, None, source)
    minors = {version_key(v)[:2] for v in arches}  # type: ignore[index]
    pinned_minor = tuple(map(int, stream.split(".")))
    newer = [".".join(map(str, m)) for m in sorted(minors) if m > pinned_minor]
    return candidate, None, source, newer


def http_roundtrip(
    method: str, url: str, headers: dict[str, str] | None = None
) -> tuple[int, dict[str, str], bytes]:
    """Low-level HTTPS request returning (status, headers, body).

    HTTP error statuses are returned (not raised) so callers can follow
    registry auth challenges. Only connection-level failures raise.
    """
    request_headers = {"User-Agent": "ExOShell-version-checker/1"}
    request_headers.update(headers or {})
    request = urllib.request.Request(url, method=method, headers=request_headers)  # noqa: S310
    try:
        with urllib.request.urlopen(request, timeout=15) as response:  # noqa: S310
            return (
                response.status,
                {key.lower(): value for key, value in response.headers.items()},
                response.read(),
            )
    except urllib.error.HTTPError as exc:
        return (
            exc.code,
            {key.lower(): value for key, value in exc.headers.items()},
            exc.read(),
        )
    except (urllib.error.URLError, TimeoutError) as exc:
        raise LookupError(f"{url}: {exc}") from exc


def registry_bearer_token(
    registry: str, repo: str, roundtrip: Roundtrip = http_roundtrip
) -> str | None:
    """Fetch an anonymous pull token, following the registry bearer challenge."""
    status, headers, _ = roundtrip(
        "GET", f"https://{registry}/v2/", {"Accept": "application/json"}
    )
    challenge = headers.get("www-authenticate", "")
    match = re.search(r'Bearer realm="([^"]+)"(?:.*service="([^"]+)")?', challenge)
    if status != 401 or not match:
        if status == 200:
            return None
        raise LookupError(
            f"https://{registry}/v2/: expected a bearer challenge, got HTTP {status}"
        )
    realm, service = match.group(1), match.group(2) or registry
    params = urllib.parse.urlencode(
        {"service": service, "scope": f"repository:{repo}:pull"}
    )
    status, _, body = roundtrip("GET", f"{realm}?{params}")
    if status != 200:
        raise LookupError(f"{realm}: anonymous token request got HTTP {status}")
    try:
        data = json.loads(body)
    except (ValueError, UnicodeError) as exc:
        raise LookupError(f"{realm}: invalid token JSON: {exc}") from exc
    token = data.get("token") or data.get("access_token")
    if not token:
        raise LookupError(f"{realm}: token response carries no token")
    return token


def registry_tags(
    registry: str, repo: str, token: str | None, roundtrip: Roundtrip = http_roundtrip
) -> list[str]:
    url = f"https://{registry}/v2/{repo}/tags/list"
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    status, _, body = roundtrip("GET", url, headers)
    if status != 200:
        raise LookupError(f"{url}: HTTP {status}")
    try:
        tags = json.loads(body).get("tags") or []
    except (ValueError, UnicodeError, AttributeError) as exc:
        raise LookupError(f"{url}: invalid tags JSON: {exc}") from exc
    return tags


def registry_manifest_digest(
    registry: str,
    repo: str,
    reference: str,
    token: str | None,
    roundtrip: Roundtrip = http_roundtrip,
) -> str:
    url = f"https://{registry}/v2/{repo}/manifests/{reference}"
    headers = {
        "Accept": "application/vnd.oci.image.index.v1+json, "
        "application/vnd.docker.distribution.manifest.list.v2+json, "
        "application/vnd.oci.image.manifest.v1+json, "
        "application/vnd.docker.distribution.manifest.v2+json"
    }
    if token:
        headers["Authorization"] = "Bearer " + token
    status, response_headers, _ = roundtrip("HEAD", url, headers)
    if status != 200:
        raise LookupError(f"{url}: HTTP {status}")
    digest = response_headers.get("docker-content-digest")
    if not digest:
        raise LookupError(f"{url}: manifest digest header missing")
    return digest


def base_image_check(pinned: str, lag: int, roundtrip: Roundtrip | None = None) -> Row:
    """Check the BASE_IMAGE date tag and digest pin against the registry."""
    roundtrip = roundtrip if roundtrip is not None else http_roundtrip
    row = {
        "pin": BASE_PIN,
        "pinned": pinned,
        "candidate": None,
        "digest": None,
        "date": None,
        "source": None,
        "status": "error",
        "note": None,
    }
    try:
        registry, repo, pinned_tag, pinned_digest = parse_base_image(pinned)
    except ValueError as exc:
        row["note"] = str(exc)
        return row
    source = f"https://{registry}/v2/{repo}/tags/list"
    row["source"] = source
    try:
        token = registry_bearer_token(registry, repo, roundtrip)
        tag_keys = {
            tag: key
            for tag in registry_tags(registry, repo, token, roundtrip)
            if (key := base_tag_key(tag))
        }
        dated = sorted(tag_keys, key=tag_keys.__getitem__, reverse=True)
        if len(dated) <= lag:
            raise LookupError(
                f"only {len(dated)} dated tag(s) available; --lag {lag} requires {lag + 1}"
            )
        candidate = dated[lag]
        row["candidate"] = candidate
        try:
            row["digest"] = registry_manifest_digest(
                registry, repo, candidate, token, roundtrip
            )
        except LookupError as exc:
            raise AssetError(str(exc), candidate, None, source) from exc
        if candidate != pinned_tag:
            row["status"] = "upgrade"
            row["note"] = (
                f"bump ARG BASE_IMAGE to {candidate}, rebuild green, "
                f"then digest-pin @{row['digest']}"
            )
        elif not pinned_digest:
            row["status"] = "current"
            row["note"] = (
                f"tag is current but has no digest pin; pin @{row['digest']} "
                "after a green build"
            )
        elif pinned_digest != row["digest"]:
            row["status"] = "upgrade"
            row["note"] = (
                f"tag digest drifted; re-pin @{row['digest']} (pinned {pinned_digest})"
            )
        else:
            row["status"] = "current"
    except AssetError as exc:
        row.update(candidate=exc.candidate, date=exc.date, source=exc.source)
        row["note"] = str(exc)
    except (LookupError, ValueError) as exc:
        row["note"] = str(exc)
    return row


def check(
    pin: str,
    pinned: str,
    lag: int,
    get: Getter = fetch,
    roundtrip: Roundtrip | None = None,
) -> Row:
    if pin == BASE_PIN:
        return base_image_check(pinned, lag, roundtrip)
    if pin in NPM:
        source = "https://registry.npmjs.org/" + urllib.parse.quote(NPM[pin], safe="")
    elif pin in GITHUB:
        source = f"https://api.github.com/repos/{GITHUB[pin][0]}/releases?per_page=100"
    else:
        source = {
            "CLAUDE_VERSION": CLAUDE_BASE + "/stable",
            "GLAB_VERSION": "https://gitlab.com/api/v4/projects/34675721/releases?per_page=100",
            "OC_VERSION": "https://api.github.com/repos/openshift/cincinnati-graph-data/contents/channels",
            **{pin: f"https://pypi.org/pypi/{name}/json" for pin, name in PYPI.items()},
            "NODE_VERSION": NODE_DIST_INDEX,
            "PYTHON_VERSION": "https://github.com/astral-sh/uv",
        }[pin]
    row = {
        "pin": pin,
        "pinned": pinned,
        "candidate": None,
        "date": None,
        "source": source,
        "status": "error",
        "note": None,
    }
    try:
        if pin == "NPM_VERSION":
            major = pinned.split(".")[0]
            candidate, date, source = npm_release(pin, lag, get, major)
            latest = get(source)["dist-tags"]["latest"]
            if latest.split(".")[0] != major:
                row["note"] = f"newer major line: {latest}"
        elif pin in NPM:
            candidate, date, source = npm_release(pin, lag, get)
        elif pin in GITHUB:
            candidate, date, source = github_release(pin, lag, get)
        elif pin == "CLAUDE_VERSION":
            candidate, date, source = claude_release(lag, get)
        elif pin == "GLAB_VERSION":
            candidate, date, source = glab_release(lag, get)
        elif pin in PYPI:
            candidate, date, source = pypi_release(lag, get, PYPI[pin])
        elif pin == "OC_VERSION":
            candidate, date, source, newer = oc_release(pinned, lag, get)
            if newer:
                row["note"] = "newer streams: " + ", ".join(newer)
        elif pin == "NODE_VERSION":
            candidate, date, source, newer = node_release(pinned, lag, get)
            if newer:
                row["note"] = "newer major lines: " + ", ".join(newer)
        elif pin == "PYTHON_VERSION":
            uv = parse_pins()["UV_VERSION"]
            candidate, date, source, newer = python_release(pinned, uv, lag, get)
            if newer:
                row["note"] = "newer minor lines: " + ", ".join(newer)
        row.update(candidate=candidate, date=date, source=source)
        pinned_key = version_key(pinned)
        candidate_key = version_key(candidate)
        if pinned_key is None:
            raise LookupError("pinned version is not numeric semver")
        if candidate_key is None:
            raise LookupError("candidate version is not numeric semver")
        row["status"] = (
            "upgrade"
            if candidate_key > pinned_key
            else ("current" if candidate == pinned else "ahead; no downgrade")
        )
    except AssetError as exc:
        row.update(candidate=exc.candidate, date=exc.date, source=exc.source)
        row["note"] = str(exc)
    except (LookupError, KeyError, TypeError, ValueError, urllib.error.URLError) as exc:
        row["note"] = (row["note"] + "; " if row["note"] else "") + str(exc)
    return row


def listed_sha256(text: str, name: str, order: Sequence[str] | None = None) -> str:
    """Find the SHA-256 of `name` in a published checksum list.

    Lists use `HASH  NAME` lines. yq publishes `NAME HASH HASH ...` instead, where
    `order` names the algorithm of each hash.
    """
    for line in text.splitlines():
        fields = line.split()
        if order is not None:
            if fields[:1] != [name] or len(fields) != len(order) + 1:
                continue
            value = fields[1 + order.index("SHA-256")]
        elif len(fields) == 2 and fields[1].removeprefix("*") == name:
            value = fields[0]
        else:
            continue
        if re.fullmatch(r"[0-9a-f]{64}", value):
            return value
    raise LookupError(f"no published SHA-256 for {name}")


def published_checksums(
    pin: str,
    version: str,
    get: Getter = fetch,
    roundtrip: Roundtrip = http_roundtrip,
) -> dict[str, str]:
    """Return the checksum ARGs that belong to one pinned version."""
    tool = pin.removesuffix("_VERSION")
    if pin == "UV_VERSION":
        registry, repo = "ghcr.io", "astral-sh/uv"
        token = registry_bearer_token(registry, repo, roundtrip)
        return {
            "UV_DIGEST": registry_manifest_digest(
                registry, repo, version, token, roundtrip
            )
        }
    if pin == "CLAUDE_VERSION":
        platforms = get(f"{CLAUDE_BASE}/{version}/manifest.json")["platforms"]
        result = {
            f"{tool}_SHA256_{suffix}": platforms[platform]["checksum"]
            for suffix, platform in (("AMD64", "linux-x64"), ("ARM64", "linux-arm64"))
        }
        if not all(re.fullmatch(r"[0-9a-f]{64}", value) for value in result.values()):
            raise LookupError(f"no published SHA-256 for Claude Code {version}")
        return result
    if pin not in CHECKSUMS:
        return {}
    url, *names = CHECKSUMS[pin]
    order = None
    if pin == "YQ_VERSION":
        order_url = url.format(v=version) + "_hashes_order"
        order = get(order_url, json_data=False).split()
        if "SHA-256" not in order:
            raise LookupError(f"{order_url}: no SHA-256 column")
    result = {}
    for (suffix, arch), name in zip(
        (("AMD64", "x86_64"), ("ARM64", "aarch64")), names, strict=True
    ):
        text = get(url.format(v=version, arch=arch), json_data=False)
        result[f"{tool}_SHA256_{suffix}"] = listed_sha256(
            text, name.format(v=version), order
        )
    return result


def set_versions(
    text: str,
    changes: dict[str, str],
    get: Getter = fetch,
    roundtrip: Roundtrip = http_roundtrip,
) -> str:
    """Return the Dockerfile text with new versions and their checksums."""
    for pin, version in changes.items():
        if pin not in PINS:
            raise ValueError(f"unknown pin: {pin}")
        if not re.fullmatch(r"\d+(?:\.\d+)+", version):
            raise ValueError(f"{pin}: not a release version: {version!r}")
        pinned = dict(re.findall(r"^ARG ([A-Z0-9_]+)=(\S+)", text, re.MULTILINE))
        values = published_checksums(pin, version, get, roundtrip)
        for name, value in values.items():
            # A published release must not change, so never overwrite this silently.
            if version == pinned.get(pin) and value != pinned.get(name):
                raise ValueError(
                    f"{name}: {version} is already pinned as {pinned.get(name)}, "
                    f"but upstream now publishes {value}"
                )
        for name, value in {pin: version, **values}.items():
            text, count = re.subn(
                rf"^ARG {name}=\S+", f"ARG {name}={value}", text, flags=re.MULTILINE
            )
            if not count:
                raise ValueError(f"Dockerfile has no ARG {name}")
    return text


def set_workflow_version(
    workflow: str, pin: str, version: str, get: Getter = fetch
) -> str:
    """Return the workflow with a new tool version and its published checksum."""
    if version_key(version) is None or version.startswith("v"):
        raise ValueError(f"{pin}: not a release version: {version!r}")
    repo, (archive, listing) = GITHUB[pin]
    base = f"https://github.com/{repo}/releases/download/v{version}/"
    checksum = listed_sha256(
        get(base + listing.format(v=version), json_data=False),
        archive.format(v=version),
    )
    name = pin.removesuffix("_VERSION") + "_SHA256"
    old_sum = re.search(rf"^ +{name}: (\S+)$", workflow, re.MULTILINE)
    if not old_sum:
        raise ValueError(f"{pin}: workflow checksum not found")
    # A published release must not change, so never overwrite this silently.
    if version == parse_workflow_pins(workflow, [pin])[pin] and checksum != old_sum[1]:
        raise ValueError(
            f"{name}: {version} is already pinned as {old_sum[1]}, "
            f"but upstream now publishes {checksum}"
        )
    for key, value in {pin: version, name: checksum}.items():
        workflow = re.sub(
            rf"^( +{key}: )\S+$", rf"\g<1>{value}", workflow, flags=re.MULTILINE
        )
    return workflow


def set_lint_versions(
    workflow: str, hooks: str, changes: dict[str, str], get: Getter = fetch
) -> tuple[str, str]:
    """Return the CI workflow and pre-commit configuration with new lint tools."""
    for pin, version in changes.items():
        workflow = set_workflow_version(workflow, pin, version, get)
        repo = GITHUB[pin][0]
        # Hooks are pinned by commit; this endpoint also resolves annotated tags.
        commit = get(f"https://api.github.com/repos/{repo}/commits/v{version}")["sha"]
        if not re.fullmatch(r"[0-9a-f]{40}", commit):
            raise ValueError(f"{pin}: unexpected commit for v{version}: {commit!r}")
        rev = rf"(  - repo: https://github\.com/{re.escape(repo)}\n    rev: )(\S+) # v(\S+)"
        old_rev = re.search(rev, hooks)
        if not old_rev:
            raise ValueError(f"{pin}: pre-commit revision not found")
        if version == old_rev[3] and commit != old_rev[2]:
            raise ValueError(
                f"{pin}: v{version} is already pinned at {old_rev[2]}, "
                f"but the tag now points to {commit}"
            )
        hooks = re.sub(rev, rf"\g<1>{commit} # v{version}", hooks)
    return workflow, hooks


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--lag",
        type=int,
        choices=(0, 1, 2),
        default=0,
        help="stable releases behind newest (default: 0)",
    )
    parser.add_argument(
        "--json", action="store_true", help="emit machine-readable report"
    )
    parser.add_argument(
        "--set",
        action="append",
        metavar="PIN=VERSION",
        help="write this version and its checksums to the pinned files (repeatable)",
    )
    args = parser.parse_args(argv)
    if args.set:
        try:
            changes = dict(item.split("=", 1) for item in args.set)
            lint = {pin: v for pin, v in changes.items() if pin in LINT_PINS}
            scan = {pin: v for pin, v in changes.items() if pin in SCAN_PINS}
            image = {pin: v for pin, v in changes.items() if pin not in lint | scan}
            # Look everything up before writing, so a failure changes nothing.
            dockerfile = set_versions(DOCKERFILE.read_text(), image)
            workflow, hooks = set_lint_versions(
                CI_WORKFLOW.read_text(), PRE_COMMIT_CONFIG.read_text(), lint
            )
            scan_workflow = IMAGE_WORKFLOW.read_text()
            for pin, version in scan.items():
                scan_workflow = set_workflow_version(scan_workflow, pin, version)
            if image:
                DOCKERFILE.write_text(dockerfile)
            if lint:
                CI_WORKFLOW.write_text(workflow)
                PRE_COMMIT_CONFIG.write_text(hooks)
            if scan:
                IMAGE_WORKFLOW.write_text(scan_workflow)
        except (OSError, LookupError, TypeError, ValueError) as exc:
            parser.exit(1, f"nothing changed: {exc}\n")
        print("Updated " + ", ".join(changes) + "; review with git diff")
        return 0
    try:
        pins = (
            parse_pins()
            | parse_workflow_pins(CI_WORKFLOW.read_text(), LINT_PINS)
            | parse_workflow_pins(IMAGE_WORKFLOW.read_text(), SCAN_PINS)
        )
    except (OSError, ValueError) as exc:
        parser.exit(2, f"pin discovery failed: {exc}\n")
    with ThreadPoolExecutor(max_workers=6) as pool:
        tasks = {
            pool.submit(check, pin, value, args.lag): pin for pin, value in pins.items()
        }
        results = {tasks[future]: future.result() for future in as_completed(tasks)}
    rows = [results[pin] for pin in (*PINS, *LINT_PINS, *SCAN_PINS, BASE_PIN)]
    if args.json:
        print(json.dumps({"lag": args.lag, "results": rows}, indent=2))
    else:
        print(f"ExOShell pinned versions (stable lag {args.lag})")
        print(
            "PIN                 PINNED       CANDIDATE    RELEASE DATE         STATUS"
        )
        for row in rows:
            pinned = row["pinned"]
            if len(pinned) > 52:
                pinned = pinned[:49] + "..."
            print(
                f"{row['pin']:<19} {pinned:<12} {(row['candidate'] or '—'):<12} {(row['date'] or '—')[:20]:<20} {row['status']}"
            )
            print(f"  source: {row['source'] or 'lookup failed'}")
            if row.get("digest"):
                print(f"  digest: {row['digest']}")
            if row["note"]:
                print(f"  note: {row['note']}")
    return 0 if all(row["status"] != "error" for row in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
