"""Private fixtures only. Never fetch a release or contact a real gateway."""
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import unittest
from unittest.mock import Mock, patch
import zipfile

FILE = Path(__file__).resolve().parents[1] / "packages/opencode/scripts/client.py"
spec = importlib.util.spec_from_file_location("opencode_client", FILE)
client = importlib.util.module_from_spec(spec)
spec.loader.exec_module(client)


class OpenCodeTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name)
        self.source = self.home / "export"
        self.source.mkdir()
        environment = patch.dict(os.environ, HOME=str(self.home), XDG_CONFIG_HOME="",
                                 SETUP_GPU_SOURCE=str(self.source), SETUP_KEY_FILE="laptop-gpu.key")
        environment.start()
        self.addCleanup(environment.stop)
        self.config = client.config_dir() / "opencode.json"
        self.profile = {"model": "home/engine/test", "providers": {"home": {
            "settings": {"baseURL": "https://gpu.test:8443/v1", "apiKey": "{env:HOME_GPU_API_KEY}"},
            "package": "@opencode/ai/providers/openai-compatible", "models": {"engine/test": {}}}},
            "plugin": ["ignored"]}
        (self.source / "opencode.json").write_text(json.dumps(self.profile))
        (self.source / "ca.pem").write_text("test CA")
        (self.source / "laptop-gpu.key").write_text("a" * 64 + "\n")

    def test_both_archive_types_reject_corruption_and_repeat_without_download(self):
        for name in ["linux-x64.tar.gz", "darwin-arm64.zip"]:
            archive = self.home / name
            payload = b"#!/bin/sh\necho fixture\n"
            if name.endswith(".zip"):
                with zipfile.ZipFile(archive, "w") as f:
                    f.writestr("opencode", payload)
                    f.writestr("../escape", b"ignored")
            else:
                with tarfile.open(archive, "w:gz") as f:
                    info = tarfile.TarInfo("opencode")
                    info.size = len(payload)
                    f.addfile(info, io.BytesIO(payload))
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                client.unpack(archive, name, self.home / "unexpected")
            with patch.object(client, "archive_name", return_value=name), \
                    patch.dict(client.ARCHIVES, {name: client.digest(archive)}), \
                    patch.dict(os.environ, SETUP_OPENCODE_ARCHIVE=str(archive)), \
                    patch.object(subprocess, "run") as run:
                client.install()
                archive.unlink()
                client.install()
                self.assertEqual(run.call_count, 2)
                self.assertEqual(run.call_args.args[0], [str(client.launcher()), "--version"])
                self.assertFalse((self.home / "escape").exists())

    def test_scp_fetches_only_the_three_named_files(self):
        source = "alice@host:/srv/client"
        dest = self.home / "stage"
        dest.mkdir()

        def copy(args, check):
            self.assertTrue(check)
            files = ["opencode.json", "ca.pem", "laptop-gpu.key"]
            self.assertEqual(args, ["scp", *[source + "/" + f for f in files], str(dest)])
            for filename in files:
                shutil.copyfile(self.source / filename, dest / filename)

        with patch.object(subprocess, "run", side_effect=copy) as run:
            client.fetch(source, "laptop-gpu.key", dest)
            for remote, key in [("-Fbad:/test", "test.key"), ("host:/foo;id", "a.key"),
                                (source, "../escape.key"), (source, "admin.token")]:
                with self.assertRaises(ValueError):
                    client.fetch(remote, key, dest)
            self.assertEqual(run.call_count, 1)

    def test_merge_backup_permissions_and_rotation(self):
        self.config.parent.mkdir(parents=True)
        self.config.write_text('{"providers":{"other":{}},"theme":"dark"}')
        with patch.object(client, "verify", return_value={self.profile["model"]}):
            client.configure()
            (self.source / "laptop-gpu.key").write_text("b" * 64)
            client.configure()
        self.assertEqual(len(list(self.config.parent.glob("opencode-backup-*"))), 1)
        saved = json.loads(self.config.read_text())
        self.assertEqual(saved["theme"], "dark")
        self.assertEqual(set(saved["providers"]), {"other", "home"})
        self.assertNotIn("plugin", saved)
        self.assertNotIn("b" * 64, self.config.read_text())
        key = self.config.parent / "home-gpu/api.key"
        self.assertEqual(key.read_text(), "b" * 64)
        for path in [self.config, key, key.with_name("ca.pem")]:
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_failed_tls_or_authentication_preserves_configuration(self):
        self.config.parent.mkdir(parents=True)
        self.config.write_text("{}")
        with patch.object(client.ssl.SSLContext, "load_verify_locations") as load_ca, \
                patch.object(client.http.client, "HTTPSConnection") as conn:
            conn.return_value.getresponse.return_value.status = 401
            with self.assertRaisesRegex(ValueError, "HTTP 401"):
                client.configure()
            tls = conn.call_args.kwargs["context"]
            self.assertEqual(tls.verify_mode, client.ssl.CERT_REQUIRED)
            self.assertTrue(tls.check_hostname)
            self.assertFalse(tls.hostname_checks_common_name)
            self.assertEqual(tls.cert_store_stats()["x509_ca"], 0)
            load_ca.assert_called_once()
            self.assertEqual(Path(load_ca.call_args.kwargs["cafile"]).name, "ca.pem")
            self.assertEqual(self.config.read_text(), "{}")
            self.assertFalse((self.config.parent / "home-gpu").exists())
            self.profile["providers"]["home"]["settings"]["baseURL"] = "http://gpu.test/v1"
            with self.assertRaises(ValueError):
                client.verify(self.profile, self.source / "ca.pem", self.source / "laptop-gpu.key")
            self.assertEqual(conn.call_count, 1)

    def test_discovery_is_read_only_until_explicit_chat(self):
        with patch.object(client, "verify", return_value={self.profile["model"]}):
            client.configure()
            with patch.object(subprocess, "run", side_effect=[
                    Mock(returncode=0, stdout="home/engine/test\n"),
                    Mock(returncode=0, stdout="home/engine/test\n"),
                    Mock(returncode=0, stdout='{"type":"text","part":{"text":"42"}}\n')]) as run:
                client.check(False)
                self.assertEqual(run.call_count, 1)
                client.check(True)
                command = run.call_args.args[0]
                self.assertIn("--standalone", command)
                self.assertIn("--archived", command)
                self.assertNotIn("--auto", command)
                self.assertNotIn("a" * 64, str(run.call_args_list))
