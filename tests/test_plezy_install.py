"""Offline unit tests for the Plezy iOS/iPadOS WatchBridge installer."""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import pathlib
import stat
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
    "installed": False,
    "blocker": "multipleDevicesMatched",
    "detail": "Multiple devices matched",
    "candidates": [
        {"udid": "IPAD-1", "name": "iPad Mini", "deviceClass": "iPad", "connectionType": "Network"},
        {"udid": "IPAD-2", "name": "iPad Pro", "deviceClass": "iPad", "connectionType": "USB"}
    ]
}))
sys.exit(1)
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


if __name__ == "__main__":
    unittest.main()
