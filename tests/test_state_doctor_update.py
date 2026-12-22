from __future__ import annotations

import io
import os
import socket
import stat
import tempfile
import textwrap
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from exoshell import compat, launcher, state
from exoshell.commands import doctor, update


class StateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        patcher = mock.patch.dict(os.environ, {"XDG_STATE_HOME": self.temp.name})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_missing_stamp_is_empty_and_silent(self) -> None:
        self.assertEqual(state.read(), {})
        self.assertIsNone(state.notice("1.0.0"))

    def test_record_round_trips_and_keeps_other_keys(self) -> None:
        state.record(state.IMAGE_KEY, "1.0.0")
        state.record(state.PROFILES_KEY, 'we"ird\\1')
        self.assertEqual(
            state.read(),
            {state.IMAGE_KEY: "1.0.0", state.PROFILES_KEY: 'we"ird\\1'},
        )

    def test_notice_names_only_stale_steps(self) -> None:
        state.record(state.IMAGE_KEY, "1.0.0")
        state.record(state.PROFILES_KEY, "2.0.0")
        notice = state.notice("2.0.0")
        self.assertIn("sandbox image", notice)
        self.assertNotIn("provider profiles", notice)
        self.assertIn("exoshell update", notice)
        self.assertEqual(state.stale("2.0.0"), [state.IMAGE_KEY])

    def test_malformed_stamp_counts_as_empty(self) -> None:
        state.stamp_path().parent.mkdir(parents=True)
        state.stamp_path().write_text("not toml [")
        self.assertEqual(state.read(), {})

    def test_unwritable_state_directory_does_not_raise(self) -> None:
        blocker = Path(self.temp.name) / "blocked"
        blocker.write_text("file")
        with mock.patch.dict(os.environ, {"XDG_STATE_HOME": str(blocker)}):
            state.record(state.IMAGE_KEY, "1.0.0")  # must not raise


class LauncherNoticeTests(unittest.TestCase):
    def test_launcher_prints_the_notice_before_running(self) -> None:
        err = io.StringIO()
        with (
            mock.patch.object(state, "notice", return_value="things predate"),
            mock.patch.object(launcher, "run", return_value=0),
            mock.patch("sys.stderr", err),
        ):
            self.assertEqual(launcher.main([]), 0)
        self.assertIn("exoshell: notice: things predate", err.getvalue())


class FakeTools:
    """Fake podman and openshell executables for doctor."""

    def __init__(
        self,
        directory: Path,
        *,
        openshell: str = "0.1.12",
        gateway: int = 0,
        image: int = 0,
        uid: str = "1000",
    ) -> None:
        directory.mkdir(exist_ok=True)
        self.write(
            directory / "podman",
            f"""
            if [ "$1" = "--version" ]; then echo "podman version 5.0"; exit 0; fi
            if [ "$1 $2" = "image exists" ]; then exit {image}; fi
            if [ "$1 $2" = "image inspect" ]; then echo "{uid}"; exit 0; fi
            exit 99""",
        )
        self.write(
            directory / "openshell",
            f"""
            if [ "$1" = "--version" ]; then echo "openshell {openshell}"; exit 0; fi
            if [ "$1" = "status" ]; then exit {gateway}; fi
            exit 99""",
        )

    @staticmethod
    def write(path: Path, body: str) -> None:
        path.write_text("#!/bin/sh\n" + textwrap.dedent(body))
        path.chmod(path.stat().st_mode | stat.S_IXUSR)


class DoctorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        patcher = mock.patch.dict(
            os.environ, {"XDG_STATE_HOME": str(self.root / "state")}
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        # Do not depend on the interpreter running the tests.
        floor = mock.patch.object(compat, "MIN_PYTHON", (3, 0))
        floor.start()
        self.addCleanup(floor.stop)
        # Never probe the sockets or gateway config of the host running tests.
        server = socket.socket(socket.AF_UNIX)
        self.addCleanup(server.close)
        server.bind(str(self.root / "podman.sock"))
        server.listen(8)
        isolated = mock.patch.dict(
            os.environ,
            {
                "OPENSHELL_PODMAN_SOCKET": str(self.root / "podman.sock"),
                "XDG_CONFIG_HOME": str(self.root / "config"),
            },
        )
        isolated.start()
        self.addCleanup(isolated.stop)
        os.environ.pop("OPENSHELL_GATEWAY_CONFIG", None)
        os.environ.pop("OPENSHELL_GATEWAY_CONFIG_DIR", None)
        # Do not read the configuration of whoever runs the tests.
        for patch in (
            mock.patch.object(Path, "cwd", return_value=self.root),
            mock.patch.object(launcher, "SYSTEM_CONFIG_FILE", self.root / "none"),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def run_doctor(self, **tools: object) -> tuple[int, str]:
        FakeTools(self.root / "bin", **tools)  # type: ignore[arg-type]
        out = io.StringIO()
        with (
            mock.patch.dict(os.environ, {"PATH": str(self.root / "bin")}),
            redirect_stdout(out),
        ):
            status = doctor.main([])
        return status, out.getvalue()

    def test_healthy_host_passes_with_stamp_warnings_only(self) -> None:
        status, out = self.run_doctor()
        self.assertEqual(status, 0)
        self.assertIn("[  ok] openshell", out)
        self.assertIn("0 failed", out)
        self.assertIn("never recorded", out)

    def test_unreachable_gateway_fails_and_missing_image_warns(self) -> None:
        status, out = self.run_doctor(image=1, gateway=1)
        self.assertEqual(status, 1)
        self.assertIn("[warn] image", out)
        self.assertIn("run `exoshell image pull`", out)
        self.assertIn("openshell status failed", out)

    def test_image_without_the_pinned_uid_fails(self) -> None:
        status, out = self.run_doctor(uid="<no value>")
        self.assertEqual(status, 1)
        self.assertIn("[FAIL] image", out)
        self.assertIn("expected 1000", out)

    def test_gateway_userns_is_checked_when_config_is_local(self) -> None:
        config = self.root / "gateway.toml"
        config.write_text(
            '[openshell]\nversion = 2\n[openshell.drivers.podman]\nuserns = "keep-id"\n'
        )
        with mock.patch.dict(os.environ, {"OPENSHELL_GATEWAY_CONFIG": str(config)}):
            status, out = self.run_doctor()
        self.assertEqual(status, 0)
        self.assertIn("[warn] gateway userns", out)
        self.assertIn('userns = "keep-id:uid=1000,gid=1000"', out)
        config.write_text(
            "[openshell]\nversion = 2\n[openshell.drivers.podman]\n"
            'userns = "keep-id:uid=1000,gid=1000"\n'
        )
        with mock.patch.dict(os.environ, {"OPENSHELL_GATEWAY_CONFIG": str(config)}):
            _, out = self.run_doctor()
        self.assertIn("[  ok] gateway userns", out)

    def test_retired_image_in_the_configuration_warns(self) -> None:
        config = self.root / ".exoshell.local.toml"
        config.write_text('image = "localhost/exoshell-local:latest"\n')
        status, out = self.run_doctor()
        self.assertEqual(status, 0)
        self.assertIn("[warn] configured image", out)
        self.assertIn(f"remove the `image` line from {config}", out)

    def test_other_configured_images_are_not_reported(self) -> None:
        config = self.root / ".exoshell.local.toml"
        config.write_text('image = "localhost/exoshell-local-ca:latest"\n')
        _, out = self.run_doctor()
        self.assertNotIn("configured image", out)

    def test_unreadable_configuration_warns(self) -> None:
        (self.root / ".exoshell.local.toml").write_text("image = \n")
        status, out = self.run_doctor()
        self.assertEqual(status, 0)
        self.assertIn("[warn] configured image", out)

    def test_configured_socket_that_is_missing_fails(self) -> None:
        config = self.root / "gateway.toml"
        missing = self.root / "gone.sock"
        config.write_text(f'[openshell.drivers.podman]\nsocket_path = "{missing}"\n')
        with mock.patch.dict(os.environ, {"OPENSHELL_GATEWAY_CONFIG": str(config)}):
            os.environ.pop("OPENSHELL_PODMAN_SOCKET")
            status, out = self.run_doctor()
        self.assertEqual(status, 1)
        self.assertIn("[FAIL] podman socket", out)
        self.assertIn(str(missing), out)

    def test_missing_default_socket_names_the_systemd_unit(self) -> None:
        missing = self.root / "gone.sock"
        config = self.root / "gateway.toml"
        config.write_text("[openshell]\nversion = 2\n")
        with mock.patch.object(doctor, "_default_sockets", return_value=[missing]):
            os.environ.pop("OPENSHELL_PODMAN_SOCKET")
            status, out = self.run_doctor()
            self.assertEqual(status, 0)
            self.assertIn("[warn] podman socket", out)
            with mock.patch.dict(os.environ, {"OPENSHELL_GATEWAY_CONFIG": str(config)}):
                status, out = self.run_doctor()
        self.assertEqual(status, 1)
        self.assertIn("[FAIL] podman socket", out)
        self.assertIn("systemctl --user enable --now podman.socket", out)

    def test_other_openshell_version_warns(self) -> None:
        status, out = self.run_doctor(openshell="0.1.5")
        self.assertEqual(status, 0)
        self.assertIn("[warn] openshell", out)

    def test_missing_tools_fail(self) -> None:
        out = io.StringIO()
        with (
            mock.patch.dict(os.environ, {"PATH": str(self.root / "empty")}),
            redirect_stdout(out),
        ):
            status = doctor.main([])
        self.assertEqual(status, 1)
        self.assertIn("[FAIL] podman", out.getvalue())

    def test_stale_stamp_is_reported(self) -> None:
        state.record(state.IMAGE_KEY, "0.0.1")
        _, out = self.run_doctor()
        self.assertIn("last done with 0.0.1", out)


class UpdateTests(unittest.TestCase):
    def run_update(self, *arguments: str, answers: tuple[str, ...] = ()):
        with (
            mock.patch.object(update.image_pull, "main", return_value=0) as build,
            mock.patch.object(
                update.providers_sync, "main", return_value=0
            ) as profiles,
            mock.patch("builtins.input", side_effect=list(answers)),
            redirect_stdout(io.StringIO()),
        ):
            status = update.main(list(arguments))
        return status, build, profiles

    def test_yes_runs_both_steps_without_prompting(self) -> None:
        status, build, profiles = self.run_update("--yes")
        self.assertEqual(status, 0)
        build.assert_called_once_with([])
        profiles.assert_called_once_with(["--yes"])

    def test_declined_steps_are_skipped(self) -> None:
        _, build, profiles = self.run_update(answers=("n", "n"))
        build.assert_not_called()
        profiles.assert_not_called()

    def test_flags_skip_steps(self) -> None:
        _, build, profiles = self.run_update("--yes", "--no-image")
        build.assert_not_called()
        profiles.assert_called_once()

    def test_first_failure_sets_status_but_later_steps_still_run(self) -> None:
        with (
            mock.patch.object(update.image_pull, "main", return_value=3),
            mock.patch.object(
                update.providers_sync, "main", return_value=0
            ) as profiles,
            redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(update.main(["--yes"]), 3)
        profiles.assert_called_once()


class UpdateGatewayHintTests(unittest.TestCase):
    def test_update_warns_about_a_bare_keep_id_gateway(self) -> None:
        out = io.StringIO()
        with (
            mock.patch.object(
                update.gateway_config, "userns_hint", return_value="gateway userns is x"
            ),
            redirect_stdout(out),
        ):
            update.main(["--yes", "--no-image", "--no-providers"])
        self.assertIn("warning: gateway userns is x", out.getvalue())


if __name__ == "__main__":
    unittest.main()
