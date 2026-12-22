from __future__ import annotations

import io
import subprocess
import unittest
from pathlib import Path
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
            mock.patch.object(image_pull, "verify_default_image", return_value=True),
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

    def verify(
        self, gh: int | Exception, digest: str = DIGEST
    ) -> tuple[bool, list[list[str]], str]:
        calls: list[list[str]] = []

        def run(command: list[str], **_: object) -> subprocess.CompletedProcess[str]:
            calls.append(command)
            if command[0] == "podman":
                return subprocess.CompletedProcess(command, 0, digest + "\n", "")
            if isinstance(gh, Exception):
                raise gh
            return subprocess.CompletedProcess(command, gh, "", "gh message")

        with (
            mock.patch.object(image_pull.subprocess, "run", side_effect=run),
            mock.patch("sys.stdout", new=io.StringIO()),
            mock.patch("sys.stderr", new=io.StringIO()) as stderr,
        ):
            return image_pull.verify_default_image(), calls, stderr.getvalue()

    def test_checks_the_pulled_digest_against_workflow_and_ref(self) -> None:
        for version, workflow, ref in (
            ("0.0.0.dev0", "image.yaml", "refs/heads/main"),
            ("1.2.3", "release.yaml", "refs/tags/v1.2.3"),
        ):
            with (
                self.subTest(version=version),
                mock.patch.object(
                    images, "signer", return_value=images.signer(version)
                ),
            ):
                passed, calls, _ = self.verify(0)
                self.assertTrue(passed)
                self.assertIn(f"oci://{images.REGISTRY_IMAGE}@{self.DIGEST}", calls[1])
                self.assertIn(f"--source-ref={ref}", calls[1])
                self.assertIn(
                    f"--signer-workflow=Tojaj/ExOShell/.github/workflows/{workflow}",
                    calls[1],
                )

    def test_a_failed_check_is_an_error(self) -> None:
        passed, _, stderr = self.verify(1)
        self.assertFalse(passed)
        self.assertIn("gh message", stderr)
        self.assertFalse(self.verify(0, digest="")[0])

    def test_missing_or_signed_out_gh_only_warns(self) -> None:
        for gh in (FileNotFoundError(), image_pull.GH_NOT_SIGNED_IN):
            with self.subTest(gh=gh):
                passed, _, stderr = self.verify(gh)
                self.assertTrue(passed)
                self.assertIn("warning", stderr)

    def test_an_unverified_image_fails_the_pull(self) -> None:
        with (
            mock.patch.object(image_pull, "podman", return_value=0),
            mock.patch.object(image_pull, "verify_default_image", return_value=False),
            mock.patch.object(state, "record") as record,
        ):
            self.assertEqual(image_pull.main([]), 1)
        record.assert_not_called()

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
