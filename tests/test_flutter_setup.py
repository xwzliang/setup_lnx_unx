"""Offline tests for the Flutter macOS setup package and script."""
import os
from pathlib import Path
import stat
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from setup_tool import catalog
from test_setup import invoke

ROOT = catalog.ROOT
MAC_SCRIPT = ROOT / "packages/flutter/scripts/apps/flutter_mac_install.sh"


def _write_executable(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


class FlutterMacSetupTests(unittest.TestCase):
    def test_combined_setup_preview_on_macos(self):
        with patch("subprocess.run", side_effect=AssertionError("preview ran a process")):
            code, output, error = invoke("setup", "flutter", "--os", "macos")
        self.assertEqual(code, 0, error)
        self.assertIn("brew install --cask flutter", output)
        self.assertIn("Recipe: flutter-mac-configure", output)
        self.assertLess(output.index("brew install --cask flutter"), output.index("Recipe: flutter-mac-configure"))

    def test_macos_configure_installs_cocoapods_and_handles_missing_xcode(self):
        with tempfile.TemporaryDirectory(prefix="flutter-mac-setup-") as tmp:
            tmp_path = Path(tmp)
            bin_dir = tmp_path / "bin"
            bin_dir.mkdir()
            log_file = tmp_path / "calls.log"

            _write_executable(
                bin_dir / "brew",
                f"""#!/usr/bin/env bash
echo "brew $*" >> "{log_file}"
if [[ "$1" == "--prefix" ]]; then
  echo "{tmp_path}"
  exit 0
fi
if [[ "$1" == "list" && "$2" == "--formula" && "$3" == "cocoapods" ]]; then
  exit 1
fi
exit 0
""",
            )
            _write_executable(
                bin_dir / "flutter",
                f"""#!/usr/bin/env bash
echo "flutter $*" >> "{log_file}"
exit 0
""",
            )

            env = dict(os.environ)
            env["PATH"] = f"{bin_dir}:/usr/bin:/bin"
            env["XCODE_APP"] = str(tmp_path / "MissingXcode.app")

            result = subprocess.run(
                ["bash", "-e", "-o", "pipefail", str(MAC_SCRIPT)],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Xcode is not installed", result.stdout)
            calls = log_file.read_text(encoding="utf-8").splitlines()
            self.assertIn("brew install cocoapods", calls)
            self.assertIn("flutter config --enable-macos-desktop", calls)
            self.assertIn("flutter --version", calls)
            self.assertIn("flutter doctor", calls)

    def test_macos_configure_skips_installed_cocoapods_and_detects_configured_xcode(self):
        with tempfile.TemporaryDirectory(prefix="flutter-mac-setup-") as tmp:
            tmp_path = Path(tmp)
            bin_dir = tmp_path / "bin"
            bin_dir.mkdir()
            xcode_dev = tmp_path / "Xcode.app/Contents/Developer"
            xcode_dev.mkdir(parents=True)
            log_file = tmp_path / "calls.log"

            _write_executable(
                bin_dir / "brew",
                f"""#!/usr/bin/env bash
echo "brew $*" >> "{log_file}"
if [[ "$1" == "--prefix" ]]; then
  echo "{tmp_path}"
  exit 0
fi
if [[ "$1" == "list" && "$2" == "--formula" && "$3" == "cocoapods" ]]; then
  exit 0
fi
exit 0
""",
            )
            _write_executable(
                bin_dir / "flutter",
                f"""#!/usr/bin/env bash
echo "flutter $*" >> "{log_file}"
if [[ "$1" == "doctor" ]]; then
  exit 1
fi
exit 0
""",
            )
            _write_executable(
                bin_dir / "xcode-select",
                f"""#!/usr/bin/env bash
echo "{xcode_dev}"
""",
            )

            env = dict(os.environ)
            env["PATH"] = f"{bin_dir}:/usr/bin:/bin"
            env["XCODE_APP"] = str(tmp_path / "Xcode.app")

            result = subprocess.run(
                ["bash", "-e", "-o", "pipefail", str(MAC_SCRIPT)],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("CocoaPods is already installed", result.stdout)
            self.assertIn("Xcode developer directory is already configured", result.stdout)
            calls = log_file.read_text(encoding="utf-8").splitlines()
            self.assertNotIn("brew install cocoapods", calls)
            self.assertIn("flutter doctor", calls)


if __name__ == "__main__":
    unittest.main()
