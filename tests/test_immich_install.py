"""Exercise storage checks and deployment settings without Docker or a NAS."""

import importlib.util
from pathlib import Path
import stat
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "packages/immich/scripts/install.py"
SPEC = importlib.util.spec_from_file_location("immich_install", SCRIPT)
install = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(install)


class ImmichInstallTests(unittest.TestCase):
    def test_missing_mount_does_not_create_photo_directory(self):
        with TemporaryDirectory() as directory:
            mount = Path(directory)
            with self.assertRaisesRegex(ValueError, "Mount the OMV share"):
                install.prepare_media(mount)
            self.assertFalse((mount / "photos").exists())

    def test_media_check_cleans_its_write_probe(self):
        with TemporaryDirectory() as directory, patch.object(Path, "is_mount", return_value=True):
            mount = Path(directory)
            install.prepare_media(mount)
            self.assertEqual(list((mount / "photos").iterdir()), [])

    def test_rerun_keeps_password_and_last_bind_address(self):
        with TemporaryDirectory() as directory, patch.object(install, "docker", return_value="") as docker:
            state = Path(directory)
            self.assertEqual(install.configure(state, None), "127.0.0.1")
            env_file = state / ".env"
            password_line = env_file.read_text().splitlines()[0]
            self.assertRegex(password_line, r"^DB_PASSWORD=[0-9a-f]{64}$")
            self.assertEqual(stat.S_IMODE(env_file.stat().st_mode), 0o600)
            docker.reset_mock()

            self.assertEqual(install.configure(state, "192.0.2.10"), "192.0.2.10")
            self.assertEqual(install.configure(state, None), "192.0.2.10")
            self.assertEqual(env_file.read_text().splitlines(),
                             [password_line, "IMMICH_BIND_ADDRESS=192.0.2.10"])
            docker.assert_not_called()

    def test_existing_database_with_missing_secret_requires_recovery(self):
        with TemporaryDirectory() as directory, patch.object(
            install, "docker", side_effect=["immich_postgres\n", ""]
        ):
            state = Path(directory)
            with self.assertRaisesRegex(ValueError, "Restore its configuration"):
                install.configure(state, None)
            self.assertFalse((state / ".env").exists())
