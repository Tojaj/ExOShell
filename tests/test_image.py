from __future__ import annotations

import io
import subprocess
import unittest
import urllib.error
from email.message import Message
from pathlib import Path
from typing import Any
from unittest import mock

from exoshell import images, launcher, state
from exoshell.commands import image_pull


class ImageNameTests(unittest.TestCase):
    def test_development_versions_follow_main(self) -> None:
        for version in ("0.0.0.dev0", "1.2.0.dev3", "1.2.0+local"):
            self.assertEqual(images.base_image_tag(version), "main")

    def test_releases_use_their_version(self) -> None:
        self.assertEqual(
            images.base_image("1.2.3"), "ghcr.io/tojaj/exoshell-base:1.2.3"
        )

    def test_launcher_defaults_to_the_published_image(self) -> None:
        self.assertEqual(launcher.DEFAULTS["image"], images.default_image())
        self.assertEqual(launcher.DEFAULTS["image"], images.base_image())

    def test_gateway_userns_targets_the_pinned_ids(self) -> None:
        self.assertEqual(
            images.gateway_userns(),
            f"keep-id:uid={images.SANDBOX_UID},gid={images.SANDBOX_GID}",
        )


class PullTests(unittest.TestCase):
    def run_main(self, *arguments: str, status: int = 0) -> list[list[str]]:
        calls: list[list[str]] = []
        with (
            mock.patch.object(
                image_pull, "podman", side_effect=lambda a: calls.append(a) or status
            ),
            mock.patch.object(image_pull, "check_default_image", return_value=True),
        ):
            self.assertEqual(image_pull.main(list(arguments)), status)
        return calls

    def test_default_pulls_the_published_image_and_records_the_stamp(self) -> None:
        self.assertEqual(self.run_main(), [["pull", images.default_image()]])
        self.assertIn(state.IMAGE_KEY, state.read())

    def test_other_image_or_failure_does_not_record_the_stamp(self) -> None:
        self.run_main("--image", "example.test/other:1")
        self.run_main(status=125)
        self.assertNotIn(state.IMAGE_KEY, state.read())


class ProvenanceTests(unittest.TestCase):
    DIGEST = "sha256:" + "a" * 64

    def check(
        self,
        *arguments: str,
        gh: int = 0,
        digest: str = DIGEST,
        reply: bytes | Exception = b'{"attestations": [{"bundle": {"n": 1}}]}',
        installed: bool = True,
    ) -> tuple[int, str]:
        """Run the command with fake tools; return its status and stderr."""
        self.gh_command: list[str] = []
        self.bundles = ""

        def run(command: list[str], **_: object) -> subprocess.CompletedProcess[str]:
            if command[0] == "podman":
                return subprocess.CompletedProcess(command, 0, digest + "\n", "")
            self.gh_command = command
            option = next(item for item in command if item.startswith("--bundle="))
            self.bundles = Path(option.removeprefix("--bundle=")).read_text()
            return subprocess.CompletedProcess(command, gh, "", "gh message")

        answer = reply if isinstance(reply, Exception) else [io.BytesIO(reply)]
        with (
            mock.patch.object(image_pull, "podman", return_value=0),
            mock.patch.object(image_pull.subprocess, "run", side_effect=run),
            mock.patch.object(
                image_pull.shutil, "which", return_value="gh" if installed else None
            ),
            mock.patch.object(
                image_pull.urllib.request, "urlopen", side_effect=answer
            ) as self.urlopen,
            mock.patch.object(state, "record") as record,
            mock.patch("sys.stdout", new=io.StringIO()),
            mock.patch("sys.stderr", new=io.StringIO()) as stderr,
        ):
            status = image_pull.main(list(arguments))
        self.assertEqual(record.called, status == 0)
        return status, stderr.getvalue()

    def test_checks_the_pulled_digest_against_workflow_and_ref(self) -> None:
        for version, workflow, ref in (
            ("0.0.0.dev0", "image.yaml", "refs/heads/main"),
            ("1.2.3", "release.yaml", "refs/tags/v1.2.3"),
        ):
            signer = images.signer(version)
            with (
                self.subTest(version=version),
                mock.patch.object(images, "signer", return_value=signer),
            ):
                self.assertEqual(self.check(), (0, ""))
                self.assertIn(
                    f"oci://{images.REGISTRY_IMAGE}@{self.DIGEST}", self.gh_command
                )
                self.assertIn(f"--source-ref={ref}", self.gh_command)
                self.assertIn(
                    f"--signer-workflow=Tojaj/ExOShell/.github/workflows/{workflow}",
                    self.gh_command,
                )
                self.assertEqual(self.bundles, '{"n": 1}\n')

    def test_the_bundles_are_requested_without_a_login(self) -> None:
        self.check()
        request = self.urlopen.call_args.args[0]
        self.assertTrue(request.full_url.endswith(f"/attestations/{self.DIGEST}"))
        self.assertFalse(request.has_header("Authorization"))

    def test_failures_name_the_cause_and_the_way_out(self) -> None:
        def http(code: int) -> Exception:
            return urllib.error.HTTPError("u", code, "reason", Message(), None)

        cases: tuple[tuple[dict[str, Any], str], ...] = (
            ({"gh": 1}, "gh reported: gh message"),
            ({"digest": ""}, "Podman did not report"),
            ({"reply": b'{"attestations": []}'}, "no build record"),
            ({"reply": http(404)}, "no build record"),
            ({"reply": http(403)}, "GitHub answered HTTP Error 403"),
            ({"reply": urllib.error.URLError("offline")}, "cannot reach GitHub"),
            ({"reply": b'{"attestations": [{}]}'}, "unknown format"),
            ({"reply": b"<html>"}, "unknown format"),
        )
        for options, cause in cases:
            with self.subTest(cause=cause):
                status, stderr = self.check(**options)
                self.assertEqual(status, 1)
                self.assertIn(cause, stderr)
                self.assertIn("--no-verify", stderr)

    def test_missing_gh_only_warns(self) -> None:
        status, stderr = self.check(installed=False)
        self.assertEqual(status, 0)
        self.assertIn("gh) is not installed", stderr)
        self.urlopen.assert_not_called()

    def test_no_verify_skips_the_check_silently(self) -> None:
        self.assertEqual(self.check("--no-verify", gh=1), (0, ""))
        self.urlopen.assert_not_called()

    def test_the_named_workflows_attest_the_image(self) -> None:
        for version in ("0.0.0.dev0", "1.2.3"):
            workflow, _ = images.signer(version)
            path = Path(__file__).resolve().parents[1] / ".github/workflows" / workflow
            self.assertIn("uses: actions/attest@", path.read_text())


class SandboxIdentityTests(unittest.TestCase):
    """The base image pins the IDs the gateway's keep-id mapping targets."""

    def test_dockerfile_pins_and_labels_the_sandbox_ids(self) -> None:
        dockerfile = (
            Path(__file__).resolve().parents[1] / "sandboxes/exoshell-base/Dockerfile"
        ).read_text()
        self.assertIn(f"ARG SANDBOX_UID={images.SANDBOX_UID}\n", dockerfile)
        self.assertIn(f"ARG SANDBOX_GID={images.SANDBOX_GID}\n", dockerfile)
        self.assertIn(f'{images.UID_LABEL}="${{SANDBOX_UID}}"', dockerfile)
        self.assertIn(f'{images.GID_LABEL}="${{SANDBOX_GID}}"', dockerfile)
        self.assertNotIn("useradd -r", dockerfile)


if __name__ == "__main__":
    unittest.main()
