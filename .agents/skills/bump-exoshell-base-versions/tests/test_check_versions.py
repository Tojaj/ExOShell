import importlib.util
import json
import re
import unittest
from pathlib import Path
from unittest import mock

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/check_versions.py"
spec = importlib.util.spec_from_file_location("check_versions", SCRIPT)
checker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checker)


def nvcr_roundtrip_factory(tags, digest):
    """Fake nvcr.io registry: challenge, anonymous token, tags, digest."""

    def roundtrip(method, url, headers=None):
        if url == "https://nvcr.io/v2/":
            return (
                401,
                {
                    "www-authenticate": 'Bearer realm="https://nvcr.io/proxy_auth",'
                    'service="nvcr.io"'
                },
                b"",
            )
        if url.startswith("https://nvcr.io/proxy_auth"):
            return (200, {}, b'{"token": "test-token"}')
        if url.endswith("/tags/list"):
            return (200, {}, json.dumps({"tags": tags}).encode())
        if "/manifests/" in url:
            assert (headers or {}).get("Authorization") == "Bearer test-token"
            return (200, {"docker-content-digest": digest}, b"")
        raise AssertionError(f"unexpected request: {method} {url}")

    return roundtrip


class CheckerTests(unittest.TestCase):
    def test_pin_discovery_covers_dockerfile(self):
        self.assertEqual(
            set(checker.parse_pins()), set(checker.PINS) | {checker.BASE_PIN}
        )
        self.assertTrue(checker.PINS)

    def test_stable_filter_and_lag(self):
        versions = ["v1.2.0", "v1.3.0-rc.1", "v1.1.0", "v1.3.0"]
        self.assertEqual(checker.selected(versions, 0), "v1.3.0")
        self.assertEqual(checker.selected(versions, 1), "v1.2.0")
        self.assertEqual(checker.selected(versions, 2), "v1.1.0")
        with self.assertRaises(LookupError):
            checker.selected(versions, 3)

    def test_github_missing_asset_preserves_candidate_and_blocks_upgrade(self):
        release = {
            "tag_name": "v1.4.0",
            "draft": False,
            "prerelease": False,
            "published_at": "2026-09-20T00:00:00Z",
            "assets": [{"name": "oras_1.4.0_linux_amd64.tar.gz"}],
        }
        row = checker.check("ORAS_VERSION", "1.3.0", 0, lambda *a, **k: [release])
        self.assertEqual(row["candidate"], "1.4.0")
        self.assertEqual(row["status"], "error")
        self.assertIn("arm64", row["note"])

    def test_draft_and_prerelease_are_ignored(self):
        releases = [
            {"tag_name": "v1.6.0", "draft": True},
            {"tag_name": "v1.5.0", "prerelease": True},
            {
                "tag_name": "v1.4.0",
                "assets": [{"name": "yq_linux_amd64"}, {"name": "yq_linux_arm64"}],
            },
        ]
        row = checker.check("YQ_VERSION", "1.3.0", 0, lambda *a, **k: releases)
        self.assertEqual((row["candidate"], row["status"]), ("1.4.0", "upgrade"))

    def test_partial_network_failure_never_infers_upgrade(self):
        def denied(*args, **kwargs):
            raise LookupError("policy_denied")

        row = checker.check("GWS_VERSION", "0.22.5", 0, denied)
        self.assertIsNone(row["candidate"])
        self.assertEqual(row["status"], "error")
        self.assertIn("policy_denied", row["note"])
        self.assertIn("registry.npmjs.org", row["source"])

    def test_npm_latest_tag_caps_candidates_and_uses_publish_date(self):
        def package(version):
            return {
                "bin": {"gws": "run.js"},
                "dist": {"tarball": f"https://example.test/{version}.tgz"},
            }

        metadata = {
            "dist-tags": {"latest": "1.2.0"},
            "versions": {
                "1.1.0": package("1.1.0"),
                "1.2.0": package("1.2.0"),
                "1.3.0": package("1.3.0"),
            },
            "time": {"1.2.0": "2026-09-20T00:00:00Z"},
        }
        current = checker.check("GWS_VERSION", "1.1.0", 0, lambda *a, **k: metadata)
        self.assertEqual(
            (current["candidate"], current["date"]), ("1.2.0", "2026-09-20T00:00:00Z")
        )
        lagged = checker.check("GWS_VERSION", "1.1.0", 1, lambda *a, **k: metadata)
        self.assertEqual(lagged["candidate"], "1.1.0")

    def test_no_downgrade_and_claude_lag(self):
        def native(url, **kwargs):
            if url.endswith("/stable"):
                return "2.1.277"
            return {
                "version": "2.1.277",
                "buildDate": "2026-09-18",
                "platforms": {"linux-x64": {}, "linux-arm64": {}},
            }

        row = checker.check("CLAUDE_VERSION", "2.1.283", 0, native)
        self.assertEqual(row["status"], "ahead; no downgrade")
        lagged = checker.check("CLAUDE_VERSION", "2.1.283", 1, native)
        self.assertEqual(lagged["status"], "error")
        self.assertIn("lagged", lagged["note"])

    def test_oc_stays_in_pinned_stream(self):
        def source(url, **kwargs):
            if url.endswith("/channels"):
                return [
                    {"name": f"stable-{stream}.yaml"}
                    for stream in ("4.15", "4.16", "5.0")
                ]
            if url.endswith("stable-4.15.yaml"):
                return "name: stable-4.15\nversions:\n- 4.14.99\n- 4.15.1\n- 4.15.2\n"
            return True

        row = checker.check("OC_VERSION", "4.15.0", 0, source)
        self.assertEqual((row["candidate"], row["status"]), ("4.15.2", "upgrade"))
        self.assertEqual(row["note"], "newer streams: 5.0, 4.16")

    def test_oc_mirror_failure_preserves_candidate(self):
        def source(url, **kwargs):
            if url.endswith("/channels"):
                return [{"name": "stable-4.15.yaml"}]
            if url.endswith("stable-4.15.yaml"):
                return "versions:\n- 4.15.2\n"
            raise LookupError("policy_denied")

        row = checker.check("OC_VERSION", "4.15.0", 0, source)
        self.assertEqual(row["candidate"], "4.15.2")
        self.assertEqual(row["status"], "error")
        self.assertIn("policy_denied", row["note"])

    def test_gh_deb_assets_validated_for_both_arches(self):
        release = {
            "tag_name": "v2.93.0",
            "draft": False,
            "prerelease": False,
            "published_at": "2026-05-27T00:00:00Z",
            "html_url": "https://github.com/cli/cli/releases/tag/v2.93.0",
            "assets": [
                {"name": "gh_2.93.0_linux_amd64.deb"},
                {"name": "gh_2.93.0_linux_arm64.deb"},
            ],
        }
        row = checker.check("GH_VERSION", "2.92.0", 0, lambda *a, **k: [release])
        self.assertEqual((row["candidate"], row["status"]), ("2.93.0", "upgrade"))

    def test_gh_missing_arm64_deb_blocks_upgrade(self):
        release = {
            "tag_name": "v2.93.0",
            "draft": False,
            "prerelease": False,
            "published_at": "2026-05-27T00:00:00Z",
            "assets": [{"name": "gh_2.93.0_linux_amd64.deb"}],
        }
        row = checker.check("GH_VERSION", "2.92.0", 0, lambda *a, **k: [release])
        self.assertEqual(row["candidate"], "2.93.0")
        self.assertEqual(row["status"], "error")
        self.assertIn("arm64", row["note"])

    def test_node_stays_on_pinned_major_and_validates_tarballs(self):
        index = [
            {"version": "v22.22.1", "date": "2026-10-01", "lts": "Jod"},
            {"version": "v22.23.0", "date": "2026-11-01", "lts": "Jod"},
            {"version": "v24.1.0", "date": "2026-11-02", "lts": "Krypton"},
        ]
        seen = []

        def source(url, **kwargs):
            if url == checker.NODE_DIST_INDEX:
                return index
            if kwargs.get("method") == "HEAD" and url.endswith(".tar.gz"):
                seen.append(url)
                return True
            raise AssertionError(f"unexpected request: {url} {kwargs}")

        row = checker.check("NODE_VERSION", "22.22.1", 0, source)
        self.assertEqual((row["candidate"], row["status"]), ("22.23.0", "upgrade"))
        self.assertIn("24", row["note"])
        self.assertEqual(len(seen), 2)
        self.assertTrue(all("node-v22.23.0-linux-" in url for url in seen))

    def test_node_tarball_failure_preserves_candidate(self):
        index = [{"version": "v22.23.0", "date": "2026-11-01", "lts": "Jod"}]

        def source(url, **kwargs):
            if url == checker.NODE_DIST_INDEX:
                return index
            raise LookupError("policy_denied")

        row = checker.check("NODE_VERSION", "22.22.1", 0, source)
        self.assertEqual(row["candidate"], "22.23.0")
        self.assertEqual(row["status"], "error")
        self.assertIn("policy_denied", row["note"])

    def test_npm_stays_on_pinned_major(self):
        entry = {"bin": {"npm": "x"}, "dist": {"tarball": "https://example.test/x"}}
        metadata = {
            "dist-tags": {"latest": "12.1.0"},
            "versions": {v: entry for v in ("11.1.0", "11.2.0", "12.1.0")},
        }
        row = checker.check("NPM_VERSION", "11.1.0", 0, lambda *a, **k: metadata)
        self.assertEqual((row["candidate"], row["status"]), ("11.2.0", "upgrade"))
        self.assertIn("12.1.0", row["note"])

    def python_builds(self, *builds):
        return {
            f"{version}-{family}-{variant}-{prerelease}": {
                "name": "cpython",
                "os": "linux",
                "libc": "gnu",
                "arch": {"family": family, "variant": None},
                "variant": variant,
                "prerelease": prerelease,
                **dict(zip(("major", "minor", "patch"), version, strict=True)),
            }
            for version, family, variant, prerelease in builds
        }

    def test_python_offers_only_builds_of_the_pinned_uv_and_minor(self):
        builds = self.python_builds(
            ((3, 14, 9), "x86_64", None, ""),
            ((3, 14, 9), "aarch64", None, ""),
            ((3, 14, 10), "x86_64", "freethreaded", ""),
            ((3, 14, 11), "x86_64", None, "rc1"),
            ((3, 15, 1), "x86_64", None, ""),
        )
        urls = []

        def source(url, **kwargs):
            urls.append(url)
            return builds

        row = checker.check("PYTHON_VERSION", "3.14.3", 0, source)
        self.assertEqual((row["candidate"], row["status"]), ("3.14.9", "upgrade"))
        self.assertIn("3.15", row["note"])
        self.assertIn(f"/uv/{checker.parse_pins()['UV_VERSION']}/", urls[0])

    def test_python_missing_arm64_build_blocks_upgrade(self):
        builds = self.python_builds(((3, 14, 9), "x86_64", None, ""))
        row = checker.check("PYTHON_VERSION", "3.14.3", 0, lambda *a, **k: builds)
        self.assertEqual((row["candidate"], row["status"]), ("3.14.9", "error"))
        self.assertIn("aarch64", row["note"])

    def test_base_image_upgrade_reports_tag_and_digest(self):
        roundtrip = nvcr_roundtrip_factory(
            ["24.04", "noble-20251013", "noble-20261120.1"], "sha256:abc123"
        )
        row = checker.check(
            "BASE_IMAGE",
            "nvcr.io/nvidia/base/ubuntu:noble-20251013",
            0,
            roundtrip=roundtrip,
        )
        self.assertEqual(row["candidate"], "noble-20261120.1")
        self.assertEqual(row["digest"], "sha256:abc123")
        self.assertEqual(row["status"], "upgrade")
        self.assertIn("sha256:abc123", row["note"])

    def test_base_image_current_without_digest_pin(self):
        roundtrip = nvcr_roundtrip_factory(["noble-20261120.1"], "sha256:abc123")
        row = checker.check(
            "BASE_IMAGE",
            "nvcr.io/nvidia/base/ubuntu:noble-20261120.1",
            0,
            roundtrip=roundtrip,
        )
        self.assertEqual(row["status"], "current")
        self.assertIn("digest pin", row["note"])

    def test_base_image_current_with_matching_digest(self):
        roundtrip = nvcr_roundtrip_factory(["noble-20261120.1"], "sha256:abc123")
        row = checker.check(
            "BASE_IMAGE",
            "nvcr.io/nvidia/base/ubuntu:noble-20261120.1@sha256:abc123",
            0,
            roundtrip=roundtrip,
        )
        self.assertEqual(row["status"], "current")

    def test_base_image_registry_failure_is_an_error(self):
        def denied(method, url, headers=None):
            raise LookupError("policy_denied")

        row = checker.check(
            "BASE_IMAGE",
            "nvcr.io/nvidia/base/ubuntu:noble-20261120.1",
            0,
            roundtrip=denied,
        )
        self.assertEqual(row["status"], "error")
        self.assertIn("policy_denied", row["note"])

    def test_pypi_pins_query_their_own_package(self):
        requested = []

        def get(url):
            requested.append(url)
            wheel = {"packagetype": "bdist_wheel", "upload_time_iso_8601": "T"}
            return {"releases": {"9.1.0": [wheel], "9.2.0": [wheel]}}

        for pin, package in (
            ("PRE_COMMIT_VERSION", "pre-commit"),
            ("PYTEST_VERSION", "pytest"),
        ):
            with self.subTest(pin=pin):
                row = checker.check(pin, "9.1.0", 0, get)
                self.assertEqual(row["status"], "upgrade")
                self.assertEqual(row["candidate"], "9.2.0")
                self.assertEqual(requested[-1], f"https://pypi.org/pypi/{package}/json")


class ChecksumTests(unittest.TestCase):
    OLD, NEW = "a" * 64, "b" * 64

    def dockerfile(self, tool):
        return (
            f"ARG {tool}_VERSION=1.0.0\nFROM x\nARG {tool}_VERSION=1.0.0\n"
            f"ARG {tool}_SHA256_AMD64={self.OLD}\nARG {tool}_SHA256_ARM64={self.OLD}\n"
        )

    def test_every_direct_download_is_checked(self):
        text = checker.DOCKERFILE.read_text()
        downloads = text.count("curl -fsSL")
        self.assertEqual(text.count("| sha256sum -c -"), downloads)
        # Claude Code publishes a JSON manifest instead of a checksum list.
        pins = (*checker.CHECKSUMS, "CLAUDE_VERSION")
        self.assertEqual(len(pins), downloads)
        self.assertNotRegex(text, r"curl[^\n]*\|\s*(ba)?sh\b")
        for pin in pins:
            tool = pin.removesuffix("_VERSION")
            for arch in ("AMD64", "ARM64"):
                with self.subTest(tool=tool, arch=arch):
                    self.assertRegex(
                        text, rf"(?m)^ARG {tool}_SHA256_{arch}=[0-9a-f]{{64}}$"
                    )
                    self.assertIn(f"${{{tool}_SHA256_{arch}}}", text)

    def test_set_reads_claude_checksums_from_the_manifest(self):
        def manifest(**checksums):
            return lambda url, **_: {
                "platforms": {
                    name.replace("_", "-"): {"checksum": value}
                    for name, value in checksums.items()
                }
            }

        changes = {"CLAUDE_VERSION": "1.1.0"}
        text = checker.set_versions(
            self.dockerfile("CLAUDE"),
            changes,
            manifest(linux_x64=self.NEW, linux_arm64="c" * 64),
        )
        self.assertEqual(text.count("ARG CLAUDE_VERSION=1.1.0\n"), 2)
        self.assertIn(f"ARG CLAUDE_SHA256_AMD64={self.NEW}\n", text)
        self.assertIn(f"ARG CLAUDE_SHA256_ARM64={'c' * 64}\n", text)
        for get in (
            manifest(linux_x64=self.NEW),
            manifest(linux_x64=self.NEW, linux_arm64="x"),
        ):
            with self.assertRaises(LookupError):
                checker.set_versions(self.dockerfile("CLAUDE"), changes, get)

    def test_set_updates_every_version_line_and_both_checksums(self):
        listing = (
            f"{self.NEW}  gh_1.1.0_linux_amd64.deb\n"
            f"{'c' * 64} *gh_1.1.0_linux_arm64.deb\n"
        )
        text = checker.set_versions(
            self.dockerfile("GH"), {"GH_VERSION": "1.1.0"}, lambda *a, **k: listing
        )
        self.assertEqual(text.count("ARG GH_VERSION=1.1.0\n"), 2)
        self.assertIn(f"ARG GH_SHA256_AMD64={self.NEW}\n", text)
        self.assertIn(f"ARG GH_SHA256_ARM64={'c' * 64}\n", text)

    def test_set_reads_the_sha256_column_of_the_yq_list(self):
        def get(url, **_):
            if url.endswith("_hashes_order"):
                return "SHA-512\nSHA-256"
            return "".join(
                f"yq_linux_{arch} {'d' * 128} {self.NEW}\n"
                for arch in ("amd64", "arm64")
            )

        text = checker.set_versions(self.dockerfile("YQ"), {"YQ_VERSION": "1.1.0"}, get)
        self.assertEqual(text.count(self.NEW), 2)

    def test_set_refuses_a_changed_checksum_for_the_pinned_version(self):
        listing = "".join(
            f"{self.NEW}  gh_1.0.0_linux_{arch}.deb\n" for arch in ("amd64", "arm64")
        )
        with self.assertRaisesRegex(ValueError, "already pinned"):
            checker.set_versions(
                self.dockerfile("GH"), {"GH_VERSION": "1.0.0"}, lambda *a, **k: listing
            )

    def test_set_fails_when_a_checksum_is_not_published(self):
        with self.assertRaisesRegex(LookupError, "no published SHA-256"):
            checker.set_versions(
                self.dockerfile("GH"), {"GH_VERSION": "1.1.0"}, lambda *a, **k: ""
            )


class LintToolTests(unittest.TestCase):
    PIN = "ACTIONLINT_VERSION"

    def setUp(self):
        self.workflow = checker.CI_WORKFLOW.read_text()
        self.hooks = checker.PRE_COMMIT_CONFIG.read_text()
        self.pinned = checker.parse_workflow_pins(self.workflow, checker.LINT_PINS)

    def get(self, checksum="b" * 64, commit="c" * 40):
        def get(url, **_):
            if url.startswith("https://api.github.com/"):
                return {"sha": commit}
            version = url.split("/download/v")[1].split("/")[0]
            return "".join(
                f"{checksum}  {name.format(v=version)}\n"
                for pin in (*checker.LINT_PINS, *checker.SCAN_PINS)
                for name in checker.GITHUB[pin][1]
            )

        return get

    def test_workflow_and_hooks_pin_the_same_versions(self):
        self.assertEqual(tuple(self.pinned), checker.LINT_PINS)
        for pin, version in self.pinned.items():
            repo = checker.GITHUB[pin][0]
            with self.subTest(pin=pin):
                self.assertRegex(
                    self.hooks,
                    rf"{repo}\n    rev: [0-9a-f]{{40}} # v{re.escape(version)}\n",
                )

    def test_set_updates_both_files_and_only_the_selected_tool(self):
        for pin in checker.LINT_PINS:
            with self.subTest(pin=pin):
                workflow, hooks = checker.set_lint_versions(
                    self.workflow, self.hooks, {pin: "99.1.0"}, self.get()
                )
                self.assertEqual(
                    checker.parse_workflow_pins(workflow, checker.LINT_PINS),
                    self.pinned | {pin: "99.1.0"},
                )
                self.assertEqual(workflow.count("b" * 64), 1)
                self.assertIn(
                    f"{checker.GITHUB[pin][0]}\n    rev: {'c' * 40} # v99.1.0\n", hooks
                )
                self.assertEqual(hooks.count("c" * 40), 1)

    def test_set_updates_the_scanner_in_the_image_workflow(self):
        workflow = checker.IMAGE_WORKFLOW.read_text()
        pinned = checker.parse_workflow_pins(workflow, checker.SCAN_PINS)
        updated = checker.set_workflow_version(
            workflow, "GRYPE_VERSION", "99.1.0", self.get()
        )
        self.assertIn("      GRYPE_VERSION: 99.1.0\n", updated)
        self.assertIn(f"      GRYPE_SHA256: {'b' * 64}\n", updated)
        with self.assertRaisesRegex(ValueError, "upstream now publishes"):
            checker.set_workflow_version(
                workflow, "GRYPE_VERSION", pinned["GRYPE_VERSION"], self.get()
            )

    def test_set_refuses_a_changed_release_for_the_pinned_version(self):
        current = re.search(r"ACTIONLINT_SHA256: (\S+)", self.workflow)[1]
        changes = {self.PIN: self.pinned[self.PIN]}
        for get, message in (
            (self.get(), "upstream now publishes"),
            (self.get(checksum=current), "tag now points to"),
        ):
            with (
                self.subTest(message=message),
                self.assertRaisesRegex(ValueError, message),
            ):
                checker.set_lint_versions(self.workflow, self.hooks, changes, get)

    def test_failed_lookup_leaves_all_files_unchanged(self):
        files = (checker.DOCKERFILE, checker.CI_WORKFLOW, checker.PRE_COMMIT_CONFIG)
        before = [path.read_bytes() for path in files]
        with (
            mock.patch.object(checker, "set_versions", return_value="changed"),
            mock.patch.object(
                checker, "set_lint_versions", side_effect=LookupError("offline")
            ),
            mock.patch("sys.stderr"),
            self.assertRaises(SystemExit),
        ):
            checker.main(["--set", "GH_VERSION=9.9.9", "--set", f"{self.PIN}=9.9.9"])
        self.assertEqual([path.read_bytes() for path in files], before)


if __name__ == "__main__":
    unittest.main()
