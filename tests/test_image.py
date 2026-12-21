from __future__ import annotations

import unittest
from pathlib import Path
from unittest import mock

from exoshell import images, launcher, paths, state
from exoshell.commands import image, image_pull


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


class PullTests(unittest.TestCase):
    def run_main(self, *arguments: str, status: int = 0) -> list[list[str]]:
        calls: list[list[str]] = []
        with mock.patch.object(
            image_pull, "podman", side_effect=lambda a: calls.append(a) or status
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


class BuildTests(unittest.TestCase):
    def run_main(self, *arguments: str) -> list[list[str]]:
        calls: list[list[str]] = []
        with (
            mock.patch.object(
                image, "podman", side_effect=lambda a: calls.append(a) or 0
            ),
            mock.patch("os.getuid", return_value=1234),
            mock.patch("os.getgid", return_value=5678),
        ):
            self.assertEqual(image.main(list(arguments)), 0)
        return calls

    def test_default_layers_over_the_published_base_with_host_ids(self) -> None:
        (call,) = self.run_main()
        self.assertIn("--pull=newer", call)
        self.assertIn(f"BASE_IMAGE={images.base_image()}", call)
        self.assertIn("USER_UID=1234", call)
        self.assertIn("USER_GID=5678", call)
        self.assertEqual(call[call.index("--tag") + 1], images.LOCAL_IMAGE)
        context = Path(call[-1])
        self.assertTrue((context / "Dockerfile").is_file())

    def test_legacy_build_does_not_record_the_image_stamp(self) -> None:
        self.run_main()
        self.assertNotIn(state.IMAGE_KEY, state.read())

    def test_local_base_is_not_pulled_and_tag_is_configurable(self) -> None:
        (call,) = self.run_main(
            "--base-image", "localhost/example:latest", "--tag", "example-local"
        )
        self.assertNotIn("--pull=newer", call)
        self.assertIn("BASE_IMAGE=localhost/example:latest", call)
        self.assertEqual(call[call.index("--tag") + 1], "example-local")

    def test_from_checkout_builds_the_base_first(self) -> None:
        base_call, layer_call = self.run_main("--from-checkout")
        self.assertEqual(base_call[:3], ["build", "--tag", images.CHECKOUT_BASE_IMAGE])
        self.assertTrue(base_call[-1].endswith("sandboxes/exoshell-base"))
        self.assertIn(f"BASE_IMAGE={images.CHECKOUT_BASE_IMAGE}", layer_call)
        self.assertNotIn("--pull=newer", layer_call)

    def test_from_checkout_requires_a_checkout(self) -> None:
        with mock.patch.object(paths, "is_source_checkout", return_value=False):
            self.assertEqual(image.main(["--from-checkout"]), 1)

    def test_missing_podman_is_reported(self) -> None:
        with mock.patch("subprocess.run", side_effect=FileNotFoundError):
            self.assertEqual(image.podman(["build"]), 127)


if __name__ == "__main__":
    unittest.main()
