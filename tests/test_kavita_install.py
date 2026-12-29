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

MANAGE_SCRIPT = ROOT_DIR / "packages/kavita/scripts/manage_libraries.py"
MANAGE_SPEC = importlib.util.spec_from_file_location("kavita_manage_libraries", MANAGE_SCRIPT)
manage = importlib.util.module_from_spec(MANAGE_SPEC)
MANAGE_SPEC.loader.exec_module(manage)

INBOX_SCRIPT = ROOT_DIR / "packages/kavita/scripts/inbox.py"
INBOX_SPEC = importlib.util.spec_from_file_location("kavita_inbox", INBOX_SCRIPT)
inbox = importlib.util.module_from_spec(INBOX_SPEC)
INBOX_SPEC.loader.exec_module(inbox)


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
            mount = Path(directory).resolve() / "omv"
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

    def test_read_api_key_enforces_mode_0600(self):
        with TemporaryDirectory() as directory:
            key_file = Path(directory) / "api.key"
            key_file.write_text("secret-token\n")
            key_file.chmod(0o644)
            with self.assertRaisesRegex(ValueError, "insecure mode"):
                manage.read_api_key(key_file)
            key_file.chmod(0o600)
            self.assertEqual(manage.read_api_key(key_file), "secret-token")

    def test_discover_libraries_skips_archive_and_dotfiles(self):
        with TemporaryDirectory() as directory:
            books = Path(directory)
            for name in ("Creativity", "Story", "_archive", "_inbox", ".hidden"):
                (books / name).mkdir()
            (books / "loose.pdf").write_text("x")
            libs = manage.discover_libraries(str(books))
            self.assertEqual(
                libs,
                [
                    {"name": "Creativity", "folder": "/books/Creativity", "type": 2},
                    {"name": "Story", "folder": "/books/Story", "type": 2},
                ],
            )

    def test_sync_libraries_creates_missing_and_scans_only_new_by_default(self):
        calls = []

        def fake_api_request(_opener, url, method="GET", body=None, token=None):
            calls.append((method, url, body, token))
            if "/api/Plugin/authenticate" in url:
                return 200, {"token": "jwt-123"}
            if url.endswith("/api/Library/libraries"):
                return 200, [{
                    "id": 1,
                    "name": "Creativity",
                    "type": 2,
                    "folders": ["/books/Creativity"],
                    "excludePatterns": ["._*", ".DS_Store"],
                }]
            if url.endswith("/api/Library/update"):
                return 200, body
            if url.endswith("/api/Library/create"):
                return 200, {"id": 2, "name": body["name"]}
            if "/api/Library/scan" in url:
                return 200, None
            raise AssertionError(f"Unexpected request: {method} {url}")

        desired = [
            {"name": "Creativity", "folder": "/books/Creativity", "type": 2},
            {"name": "Story", "folder": "/books/Story", "type": 2},
        ]
        with patch.object(manage, "api_request", side_effect=fake_api_request):
            summary = manage.sync_libraries("http://127.0.0.1:5000", "api-key", desired)

        self.assertEqual(
            summary,
            {"created": ["Story"], "skipped": ["Creativity"], "updated": ["Creativity"], "scanned": ["Story"]},
        )
        update_call = next(c for c in calls if c[1].endswith("/api/Library/update"))
        self.assertIn("**/_inbox/**", update_call[2]["excludePatterns"])
        create_call = next(c for c in calls if c[1].endswith("/api/Library/create"))
        self.assertEqual(create_call[2]["folders"], ["/books/Story"])
        self.assertEqual(create_call[2]["fileGroupTypes"], [2, 3])
        self.assertIn("**/_inbox/**", create_call[2]["excludePatterns"])

    def test_inbox_init_and_list_reports_duplicates_and_junk(self):
        with TemporaryDirectory() as directory:
            books = Path(directory)
            (books / "Story" / "Existing").mkdir(parents=True)
            (books / "Trading").mkdir()
            (books / "_archive").mkdir()
            existing = books / "Story" / "Existing" / "Existing - Author.epub"
            existing.write_bytes(b"same-content")

            init_res = inbox.init_inboxes(str(books))
            self.assertEqual(sorted(init_res["created"]), ["Story/_inbox", "Trading/_inbox", "_inbox"])

            (books / "_inbox" / "dup.epub").write_bytes(b"same-content")
            (books / "Trading" / "_inbox" / ".DS_Store").write_bytes(b"junk")
            (books / "Trading" / "_inbox" / "New Book -- Jane Doe.txt").write_text("hi")

            report = inbox.list_inboxes(str(books))
            self.assertEqual(report["junk"], ["Trading/_inbox/.DS_Store"])
            by_path = {b["path"]: b for b in report["books"]}
            self.assertEqual(by_path["_inbox/dup.epub"]["exact_duplicates"], ["Story/Existing/Existing - Author.epub"])
            self.assertEqual(by_path["Trading/_inbox/New Book -- Jane Doe.txt"]["scope"], "Trading")
            self.assertEqual(by_path["Trading/_inbox/New Book -- Jane Doe.txt"]["suggested"], "Trading/New Book/New Book.txt")

    def test_inbox_suggest_target_includes_year_when_available(self):
        target = inbox.suggest_target(
            "Story",
            Path("Story/_inbox/example.epub"),
            {"title": "The Art of Character", "authors": ["David Corbett"], "year": "2013"},
        )
        self.assertEqual(target, "Story/The Art of Character/The Art of Character - David Corbett (2013).epub")
        no_dup_year = inbox.suggest_target(
            "Papers",
            Path("Papers/_inbox/paper.pdf"),
            {"title": "Narrix (2026)", "authors": ["Chao Zhang"], "year": "2026"},
        )
        self.assertEqual(no_dup_year, "Papers/Narrix (2026)/Narrix (2026) - Chao Zhang.pdf")
        self.assertEqual(inbox.extract_year_from_text("Author - Book (2019, Wiley).pdf"), "2019")
        self.assertEqual(inbox.extract_year_from_text("2013-01-18"), "2013")
        self.assertEqual(inbox.extract_year_from_text("Book (Corbett, David, 1953-).pdf"), "")
        self.assertEqual(inbox.extract_year_from_text("No Year Here.pdf"), "")

    def test_sync_libraries_batches_multiple_scans(self):
        calls = []

        def fake_api_request(_opener, url, method="GET", body=None, token=None):
            calls.append((method, url, body, token))
            if "/api/Plugin/authenticate" in url:
                return 200, {"token": "jwt-123"}
            if url.endswith("/api/Library/libraries"):
                return 200, []
            if url.endswith("/api/Library/create"):
                return 200, {"id": len(calls), "name": body["name"]}
            if url.endswith("/api/Library/scan-multiple"):
                return 200, None
            raise AssertionError(f"Unexpected request: {method} {url}")

        desired = [
            {"name": "Creativity", "folder": "/books/Creativity", "type": 2},
            {"name": "Story", "folder": "/books/Story", "type": 2},
        ]
        with patch.object(manage, "api_request", side_effect=fake_api_request):
            summary = manage.sync_libraries("http://127.0.0.1:5000", "api-key", desired)

        self.assertEqual(summary["created"], ["Creativity", "Story"])
        self.assertEqual(summary["scanned"], ["Creativity", "Story"])
        scan_calls = [c for c in calls if "scan" in c[1]]
        self.assertEqual(len(scan_calls), 1)
        self.assertTrue(scan_calls[0][1].endswith("/api/Library/scan-multiple"))
        self.assertEqual(scan_calls[0][2]["force"], False)


if __name__ == "__main__":
    unittest.main()
