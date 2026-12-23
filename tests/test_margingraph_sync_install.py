"""Unit tests for MarginGraph Sync (CouchDB 3 + Garage S3) installer without Docker or NAS."""

import importlib.util
from pathlib import Path
import stat
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "packages/margingraph-sync/scripts/install.py"
SPEC = importlib.util.spec_from_file_location("margingraph_sync_install", SCRIPT)
install = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(install)


class MarginGraphSyncInstallTests(unittest.TestCase):
    def test_missing_mount_refuses_to_create_blobs_directory(self):
        with TemporaryDirectory() as directory:
            mount = Path(directory)
            root = mount / "state"
            with self.assertRaisesRegex(ValueError, "Mount the OMV share"):
                install.prepare_storage(mount, root)
            self.assertFalse((mount / "margingraph-sync/blobs").exists())

    def test_prepare_storage_cleans_write_probe(self):
        with TemporaryDirectory() as directory, patch.object(Path, "is_mount", return_value=True):
            mount = Path(directory)
            root = mount / "state"
            blobs = install.prepare_storage(mount, root)
            self.assertEqual(list(blobs.iterdir()), [])
            self.assertTrue((root / "couchdb/data").is_dir())
            self.assertTrue((root / "garage/meta").is_dir())

    def test_configure_env_is_idempotent_and_rejects_binding_change(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            first = install.configure_env(root, "daily.local", "192.168.5.100", "9443")
            self.assertEqual(stat.S_IMODE((root / ".env").stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE((root / "config/garage.toml").stat().st_mode), 0o600)
            self.assertIn(first["rpc_secret"], (root / "config/garage.toml").read_text())

            second = install.configure_env(root)
            self.assertEqual(second["admin_password"], first["admin_password"])
            self.assertEqual(second["rpc_secret"], first["rpc_secret"])
            self.assertEqual(second["host"], "daily.local")

            with self.assertRaisesRegex(ValueError, "Refusing to change"):
                install.configure_env(root, "other.local", "192.168.5.100", "9443")

    def test_rejects_public_ipv4_and_invalid_ports(self):
        with self.assertRaisesRegex(ValueError, "private LAN"):
            install.validate_network("daily.local", "8.8.8.8", "9443")
        with self.assertRaisesRegex(ValueError, "Port"):
            install.validate_network("daily.local", "127.0.0.1", "80")

    def test_garage_parsers(self):
        status = "==== HEALTHY NODES ====\nID                Hostname  Address\n0123456789abcdef  garage    127.0.0.1:3901\n"
        self.assertEqual(install.parse_garage_node_id(status), "0123456789abcdef")
        key_out = "Key name: margingraph\nKey ID: GK0123456789abcdef\nSecret key: deadbeef01234567\n"
        self.assertEqual(install.parse_garage_key(key_out), ("GK0123456789abcdef", "deadbeef01234567"))


if __name__ == "__main__":
    unittest.main()
