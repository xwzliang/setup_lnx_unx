"""Offline unit tests for the Plezy iOS/iPadOS WatchBridge installer."""

from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import json
import pathlib
import stat
import subprocess
import tempfile
import unittest
from unittest import mock

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
SCRIPT_PATH = REPO_ROOT / "packages" / "plezy" / "scripts" / "install_ios.py"

SPEC = importlib.util.spec_from_file_location("plezy_install_ios", SCRIPT_PATH)
assert SPEC and SPEC.loader
plezy = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(plezy)


class FakeResponse:
    def __init__(self, payload: bytes) -> None:
        self._buf = io.BytesIO(payload)

    def read(self, size: int = -1) -> bytes:
        return self._buf.read(size)

    def __enter__(self) -> FakeResponse:
        return self

    def __exit__(self, *args: object) -> None:
        return None


class PlezyInstallTests(unittest.TestCase):
    def setUp(self) -> None:
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        cache_dir = stack.enter_context(tempfile.TemporaryDirectory())
        stack.enter_context(mock.patch.object(plezy, "DEFAULT_CACHE_DIR", pathlib.Path(cache_dir)))
        stack.enter_context(mock.patch.object(plezy, "installed_app", return_value=None))

    def test_select_release_asset_matches_plezy_ios_ipa(self) -> None:
        release = {
            "tag_name": "2.26.0",
            "assets": [
                {"name": "plezy-macos.dmg", "browser_download_url": "https://example.invalid/dmg"},
                {"name": "plezy-ios.ipa", "browser_download_url": "https://example.invalid/ios.ipa"},
            ],
        }
        asset = plezy.select_release_asset(release, "plezy-ios.ipa")
        self.assertEqual(asset["browser_download_url"], "https://example.invalid/ios.ipa")

    def test_select_release_asset_missing_raises_with_hint(self) -> None:
        release = {
            "tag_name": "2.26.0",
            "assets": [{"name": "plezy-alt.ipa"}],
        }
        with self.assertRaises(plezy.InstallError) as ctx:
            plezy.select_release_asset(release, "plezy-ios.ipa")
        self.assertIn("plezy-alt.ipa", str(ctx.exception))

    def test_download_release_ipa_caches_and_verifies_sha256(self) -> None:
        ipa_bytes = b"PK\x03\x04fake-plezy-ipa"
        digest = hashlib.sha256(ipa_bytes).hexdigest()
        release = {
            "tag_name": "2.26.0",
            "assets": [
                {
                    "name": "plezy-ios.ipa",
                    "browser_download_url": "https://example.invalid/plezy-ios.ipa",
                    "size": len(ipa_bytes),
                    "digest": f"sha256:{digest}",
                }
            ],
        }

        calls: list[str] = []

        def fake_urlopen(req, timeout=0):
            url = req.full_url
            calls.append(url)
            if "api.github.com" in url:
                return FakeResponse(json.dumps(release).encode("utf-8"))
            return FakeResponse(ipa_bytes)

        with tempfile.TemporaryDirectory() as tmp:
            cache_dir = pathlib.Path(tmp)
            with mock.patch.object(plezy.urllib.request, "urlopen", side_effect=fake_urlopen):
                first_path, first_tag = plezy.download_release_ipa(
                    "xwzliang/plezy", "latest", "plezy-ios.ipa", cache_dir
                )
                self.assertEqual(plezy.DEFAULT_REPO, "xwzliang/plezy")
                self.assertEqual(first_tag, "2.26.0")
                self.assertIn("xwzliang_plezy", str(first_path))
                self.assertEqual(first_path.read_bytes(), ipa_bytes)
                self.assertEqual(len(calls), 2)

                # Second call should reuse the verified cached IPA without downloading again.
                second_path, second_tag = plezy.download_release_ipa(
                    "xwzliang/plezy", "latest", "plezy-ios.ipa", cache_dir
                )
                self.assertEqual(second_path, first_path)
                self.assertEqual(second_tag, "2.26.0")
                self.assertEqual(len(calls), 3)

    def test_find_watchbridge_binary_accepts_app_bundle_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            app_bundle = pathlib.Path(tmp) / "WatchBridge.app"
            binary = app_bundle / "Contents" / "MacOS" / "iloader"
            binary.parent.mkdir(parents=True)
            binary.write_text("#!/bin/sh\n", encoding="utf-8")
            self.assertEqual(plezy.find_watchbridge_binary(str(app_bundle)), binary)

    def test_main_installs_on_single_device_class(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = pathlib.Path(tmp)
            ipa_path = tmp_path / "plezy-ios.ipa"
            ipa_path.write_bytes(b"PK\x03\x04fake")
            args_log = tmp_path / "args.json"
            fake_bin = tmp_path / "iloader"
            fake_bin.write_text(
                f"""#!/usr/bin/env python3
import json, pathlib, sys
if sys.argv[1] == "--list-devices":
    print(json.dumps({{"ok": True, "devices": [
        {{"name": "Test iPhone", "udid": "00008130-FAKE", "deviceClass": "iPhone"}}
    ]}}))
    sys.exit(0)
pathlib.Path({str(args_log)!r}).write_text(json.dumps(sys.argv[1:]))
print(json.dumps({{
    "schema": 1,
    "installed": True,
    "deviceUdid": "00008130-FAKE",
    "deviceName": "Test iPhone",
    "deviceClass": "iPhone",
    "transport": "appleDaemonUsb",
    "bundleId": "com.edde746.plezy",
    "signedBundleId": "com.edde746.plezy.TEAM123",
    "profileExpiry": 1800000000
}}))
""",
                encoding="utf-8",
            )
            fake_bin.chmod(fake_bin.stat().st_mode | stat.S_IXUSR)

            buf = io.StringIO()
            with mock.patch("sys.stdout", buf):
                rc = plezy.main(
                    [
                        "--ipa",
                        str(ipa_path),
                        "--watchbridge-bin",
                        str(fake_bin),
                        "--device-class",
                        "iphone",
                        "--device-name",
                        "Test iPhone",
                        "--transport",
                        "usb",
                    ]
                )
            self.assertEqual(rc, 0)
            recorded = json.loads(args_log.read_text(encoding="utf-8"))
            self.assertEqual(
                recorded,
                [
                    "--install-ipa",
                    str(ipa_path),
                    "--transport",
                    "usb",
                    "--device-class",
                    "iPhone",
                    "--device",
                    "00008130-FAKE",
                    "--device-name",
                    "Test iPhone",
                ],
            )
            self.assertIn("Test iPhone", buf.getvalue())
            self.assertIn("com.edde746.plezy.TEAM123", buf.getvalue())

    def test_main_all_device_class_deduplicates_and_installs_each_device(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = pathlib.Path(tmp)
            ipa_path = tmp_path / "plezy-ios.ipa"
            ipa_path.write_bytes(b"PK\x03\x04fake")
            calls_log = tmp_path / "calls.jsonl"
            fake_bin = tmp_path / "iloader"
            fake_bin.write_text(
                f"""#!/usr/bin/env python3
import json, pathlib, sys
args = sys.argv[1:]
with pathlib.Path({str(calls_log)!r}).open("a") as fh:
    fh.write(json.dumps(args) + "\\n")
if args[0] == "--list-devices":
    print(json.dumps({{
        "schema": 1,
        "ok": True,
        "devices": [
            {{"udid": "IPAD-1", "name": "My iPad", "deviceClass": "iPad", "connectionType": "Network"}},
            {{"udid": "IPHONE-1", "name": "My iPhone", "deviceClass": "iPhone", "connectionType": "Network"}},
            {{"udid": "IPHONE-1", "name": "My iPhone", "deviceClass": "iPhone", "connectionType": "USB"}},
        ],
    }}))
else:
    udid = args[args.index("--device") + 1]
    print(json.dumps({{
        "schema": 1,
        "installed": True,
        "deviceUdid": udid,
        "deviceName": "My iPad" if udid == "IPAD-1" else "My iPhone",
        "deviceClass": "iPad" if udid == "IPAD-1" else "iPhone",
        "transport": "appleDaemonUsb",
        "bundleId": "com.edde746.plezy",
        "signedBundleId": "com.edde746.plezy.TEAM123",
    }}))
""",
                encoding="utf-8",
            )
            fake_bin.chmod(fake_bin.stat().st_mode | stat.S_IXUSR)

            buf = io.StringIO()
            with mock.patch("sys.stdout", buf):
                rc = plezy.main(["--ipa", str(ipa_path), "--watchbridge-bin", str(fake_bin)])
            self.assertEqual(rc, 0)
            calls = [json.loads(line) for line in calls_log.read_text(encoding="utf-8").splitlines()]
            self.assertEqual(len(calls), 3)
            self.assertEqual(calls[0][0], "--list-devices")
            installed_udids = [c[c.index("--device") + 1] for c in calls[1:]]
            self.assertEqual(installed_udids, ["IPAD-1", "IPHONE-1"])

    def test_multiple_devices_error_lists_candidates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = pathlib.Path(tmp)
            ipa_path = tmp_path / "plezy-ios.ipa"
            ipa_path.write_bytes(b"PK\x03\x04fake")
            fake_bin = tmp_path / "iloader"
            fake_bin.write_text(
                """#!/usr/bin/env python3
import json, sys
print(json.dumps({
    "schema": 1,
    "ok": True,
    "devices": [
        {"udid": "IPAD-1", "name": "iPad Mini", "deviceClass": "iPad", "connectionType": "Network"},
        {"udid": "IPAD-2", "name": "iPad Pro", "deviceClass": "iPad", "connectionType": "USB"}
    ]
}))
sys.exit(0)
""",
                encoding="utf-8",
            )
            fake_bin.chmod(fake_bin.stat().st_mode | stat.S_IXUSR)

            err_buf = io.StringIO()
            with mock.patch("sys.stderr", err_buf):
                rc = plezy.main(
                    [
                        "--ipa",
                        str(ipa_path),
                        "--device-class",
                        "iPad",
                        "--watchbridge-bin",
                        str(fake_bin),
                    ]
                )
            self.assertEqual(rc, 1)
            err_text = err_buf.getvalue()
            self.assertIn("IPAD-1", err_text)
            self.assertIn("IPAD-2", err_text)
            self.assertIn("--device", err_text)


class PlezySkipTests(unittest.TestCase):
    def setUp(self) -> None:
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        cache_dir = stack.enter_context(tempfile.TemporaryDirectory())
        self.cache = pathlib.Path(cache_dir)
        self.argv = ["--cache-dir", cache_dir]
        self.ipa = self.cache / "plezy-ios.ipa"
        self.ipa.write_bytes(b"infuse.10")
        self.asset = {
            "name": self.ipa.name,
            "digest": "sha256:" + plezy.sha256_file(self.ipa),
            "browser_download_url": "https://example.invalid/plezy-ios.ipa",
        }
        self.release = {"tag_name": "v2.26.0-infuse.10", "assets": [self.asset]}
        self.devices = [
            {"name": "Jo’s iPad", "udid": "A", "deviceClass": "iPad"},
            {"name": "Phone", "udid": "B", "deviceClass": "iPhone"},
        ]
        self.app = {
            "bundleIdentifier": "com.edde746.plezy.TEAM",
            "version": "2.26.0", "bundleVersion": "160", "url": "file:///id/Plezy.app/",
        }
        self.output = stack.enter_context(mock.patch("sys.stdout", new_callable=io.StringIO))
        stack.enter_context(mock.patch("sys.stderr", new_callable=io.StringIO))
        stack.enter_context(mock.patch.object(plezy, "find_watchbridge_binary", return_value="iloader"))
        stack.enter_context(mock.patch.object(plezy, "list_devices", return_value=self.devices))
        stack.enter_context(mock.patch.object(plezy, "fetch_release_metadata", return_value=self.release))
        self.download = stack.enter_context(mock.patch.object(
            plezy, "download_release_ipa", return_value=(self.ipa, self.release["tag_name"])
        ))
        self.install = stack.enter_context(mock.patch.object(
            plezy, "install_ipa_with_watchbridge", side_effect=self.fake_install
        ))
        self.query = stack.enter_context(mock.patch.object(plezy.subprocess, "run"))
        self.set_apps([self.app])

    def set_apps(self, apps):
        payload = {"info": {"outcome": "success"}, "result": {"apps": apps}}
        self.query.return_value.stdout = json.dumps(payload)

    def fake_install(self, binary, ipa, *, device_udid, **kwargs):
        return {"deviceUdid": device_udid, "signedBundleId": self.app["bundleIdentifier"]}

    def run_recipe(self, *extra, status=0):
        self.install.reset_mock()
        self.download.reset_mock()
        self.assertEqual(plezy.main([*self.argv, *extra]), status)
        return [call.kwargs["device_udid"] for call in self.install.call_args_list]

    def test_only_installs_missing_devices_and_skips_the_download_when_current(self):
        self.assertEqual(self.run_recipe("--device-name", "JO's iPad"), ["A"])
        self.assertEqual(self.run_recipe("--dry-run"), [])
        self.assertIn("Skipping Jo’s iPad", self.output.getvalue())
        self.assertIn("Would install Plezy (v2.26.0-infuse.10) on Phone", self.output.getvalue())
        self.download.assert_not_called()
        self.assertEqual(self.run_recipe(), ["B"])
        self.assertEqual(self.run_recipe(), [])
        self.download.assert_not_called()
        self.assertEqual(self.run_recipe("--device", "B", "--force-reinstall"), ["B"])

    def test_different_ipa_with_identical_version_and_build_requires_install(self):
        self.assertEqual(self.run_recipe(), ["A", "B"])
        self.ipa.write_bytes(b"infuse.11")
        self.asset["digest"] = "sha256:" + plezy.sha256_file(self.ipa)
        self.assertEqual(self.run_recipe(), ["A", "B"])
        self.assertEqual(self.run_recipe("--ipa", str(self.ipa)), [])
        self.ipa.write_bytes(b"local rebuild")
        self.assertEqual(self.run_recipe("--ipa", str(self.ipa)), ["A", "B"])

    def test_missing_replaced_or_unverifiable_app_is_not_skipped(self):
        self.assertEqual(self.run_recipe(), ["A", "B"])
        for change in ({"url": "file:///other/"}, {"bundleVersion": "161"}, {"version": "3.0"}):
            self.set_apps([{**self.app, **change}])
            self.assertEqual(self.run_recipe(), ["A", "B"])
        self.set_apps([])
        self.assertEqual(self.run_recipe(), ["A", "B"])
        self.set_apps([self.app])
        self.assertEqual(self.run_recipe(), ["A", "B"])
        self.query.side_effect = subprocess.TimeoutExpired("devicectl", 12)
        self.assertEqual(self.run_recipe(), ["A", "B"])

    def test_failed_device_retries_independently(self):
        self.install.side_effect = [
            plezy.InstallError("failed"),
            self.fake_install(None, None, device_udid="B"),
        ]
        self.assertEqual(self.run_recipe(status=1), ["A", "B"])
        self.install.side_effect = self.fake_install
        self.assertEqual(self.run_recipe(), ["A"])

    def test_expired_profile_corrupt_receipt_and_changed_signing_team(self):
        self.assertEqual(self.run_recipe(), ["A", "B"])
        args = plezy.build_parser().parse_args(self.argv)
        path = plezy.receipt_path(args, "A")
        receipt = json.loads(path.read_text())
        receipt["profileExpiry"] = 1
        path.write_text(json.dumps(receipt))
        plezy.receipt_path(args, "B").write_text("broken")
        self.assertEqual(self.run_recipe(), ["A", "B"])
        self.assertEqual(self.run_recipe("--team", "ANOTHER"), ["A", "B"])

    def test_missing_release_digest_uses_downloaded_bytes(self):
        del self.asset["digest"]
        self.assertEqual(self.run_recipe(), ["A", "B"])
        self.assertEqual(self.run_recipe(), [])
        self.download.assert_called_once()


if __name__ == "__main__":
    unittest.main()
