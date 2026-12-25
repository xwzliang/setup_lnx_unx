"""Unit tests for Kavita Docker Compose installer and junk cleaner without Docker or NAS."""

import importlib.util
from pathlib import Path
import stat
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch


ROOT_DIR = Path(__file__).resolve().parents[1]
INSTALL_SCRIPT = ROOT_DIR / "packages/kavita/scripts/install.py"
CLEAN_SCRIPT = ROOT_DIR / "packages/kavita/scripts/clean_junk.py"

INSTALL_SPEC = importlib.util.spec_from_file_location("kavita_install", INSTALL_SCRIPT)
install = importlib.util.module_from_spec(INSTALL_SPEC)
INSTALL_SPEC.loader.exec_module(install)

CLEAN_SPEC = importlib.util.spec_from_file_location("kavita_clean_junk", CLEAN_SCRIPT)
clean = importlib.util.module_from_spec(CLEAN_SPEC)
CLEAN_SPEC.loader.exec_module(clean)


class KavitaInstallTests(unittest.TestCase):
    def test_rejects_public_ip_and_invalid_ports(self):
        with self.assertRaisesRegex(ValueError, "private LAN"):
            install.validate_network("8.8.8.8", "5000")
        with self.assertRaisesRegex(ValueError, "Port"):
            install.validate_network("127.0.0.1", "80")
        with self.assertRaisesRegex(ValueError, "Port"):
            install.validate_network("127.0.0.1", "abc")

    def test_rejects_unmounted_omv_books_dir(self):
        with TemporaryDirectory() as directory:
            mount = Path(directory) / "omv"
            books = mount / "books"
            books.mkdir(parents=True)
            with patch.object(Path, "is_mount", return_value=False):
                with self.assertRaisesRegex(ValueError, "Mount the OMV share"):
                    install.validate_books_dir(str(books), omv_mount=mount)

    def test_rejects_symlink_and_relative_books_dir(self):
        with TemporaryDirectory() as directory:
            real_dir = Path(directory) / "real"
            real_dir.mkdir()
            link = Path(directory) / "link"
            link.symlink_to(real_dir)
            with self.assertRaisesRegex(ValueError, "absolute"):
                install.validate_books_dir("relative/books")
            with self.assertRaisesRegex(ValueError, "symlinked"):
                install.validate_books_dir(str(link))

    def test_configure_env_is_idempotent_and_rejects_binding_change(self):
        with TemporaryDirectory() as directory:
            root = Path(directory) / "state"
            books = Path(directory) / "books"
            books.mkdir()
            first = install.configure_env(
                root,
                address_override="192.168.5.100",
                port_override="5000",
                books_dir_override=str(books),
                tz_override="Asia/Shanghai",
            )
            env_path = root / ".env"
            self.assertEqual(stat.S_IMODE(env_path.stat().st_mode), 0o600)
            self.assertEqual(first["address"], "192.168.5.100")
            self.assertEqual(first["port"], "5000")
            self.assertEqual(first["books_dir"], str(books))
            self.assertEqual(first["tz"], "Asia/Shanghai")

            second = install.configure_env(root)
            self.assertEqual(second, first)

            with self.assertRaisesRegex(ValueError, "Refusing to change"):
                install.configure_env(root, address_override="127.0.0.1")

            with self.assertRaisesRegex(ValueError, "Refusing to change"):
                install.configure_env(root, port_override="5050")

    def test_configure_env_refuses_existing_config_without_env(self):
        with TemporaryDirectory() as directory:
            root = Path(directory) / "state"
            (root / "config").mkdir(parents=True)
            (root / "config" / "kavita.db").write_text("db")
            books = Path(directory) / "books"
            books.mkdir()
            with self.assertRaisesRegex(ValueError, "without .env"):
                install.configure_env(root, books_dir_override=str(books))

    def test_clean_junk_removes_only_macos_sidecars(self):
        with TemporaryDirectory() as directory:
            books = Path(directory) / "books"
            sub = books / "Story" / "Example"
            sub.mkdir(parents=True)
            (books / ".DS_Store").write_bytes(b"junk")
            (sub / "._book.epub").write_bytes(b"junk")
            keep = sub / "book.epub"
            keep.write_bytes(b"real-book")
            removed = clean.clean_junk(str(books))
            self.assertEqual(sorted(removed), [".DS_Store", "Story/Example/._book.epub"])
            self.assertTrue(keep.exists())


if __name__ == "__main__":
    unittest.main()
