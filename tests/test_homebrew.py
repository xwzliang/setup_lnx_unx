"""Exercise macOS Homebrew installation recipe with temporary shims."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from test_setup import invoke

SCRIPT = Path(__file__).resolve().parents[1] / "packages/homebrew/scripts/macos/install_homebrew.sh"


class HomebrewMacOSTests(unittest.TestCase):
    def _create_shim(self, bindir: Path, name: str, body: str) -> Path:
        bindir.mkdir(exist_ok=True)
        path = bindir / name
        path.write_text(f"#!/bin/sh\n{body}\n")
        path.chmod(0o755)
        return path

    def test_preview_and_alias_work_without_subprocesses(self):
        with patch("subprocess.run", side_effect=AssertionError("preview ran a process")):
            code, output, error = invoke("install", "homebrew", "--os", "macos")
        self.assertEqual(code, 0, error)
        self.assertIn("Nothing executed", output)
        self.assertIn("Recipe: install-homebrew", output)

        code, show_output, error = invoke("show", "brew", "--os", "macos")
        self.assertEqual(code, 0, error)
        self.assertIn("homebrew —", show_output)
        self.assertIn("install-homebrew", show_output)

    def test_skips_download_when_brew_is_on_path(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            bindir = root / "bin"
            log = root / "commands.log"
            self._create_shim(bindir, "uname", 'echo "Darwin"')
            self._create_shim(bindir, "brew", "exit 0")
            self._create_shim(bindir, "curl", f'printf "curl %s\\n" "$*" >> "{log}"\nexit 99')

            env = dict(os.environ, SETUP_OS="macos", PATH=f"{bindir}:/usr/bin:/bin")
            result = subprocess.run(
                ["bash", "-e", "-o", "pipefail", str(SCRIPT)],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("already installed", result.stdout)
            self.assertNotIn("shellenv", result.stdout)
            self.assertFalse(log.exists())

    def test_skips_download_and_prints_shellenv_when_brew_exists_outside_path(self):
        existing = next(
            (p for p in ("/opt/homebrew/bin/brew", "/usr/local/bin/brew") if os.access(p, os.X_OK)),
            None,
        )
        if not existing:
            self.skipTest("Homebrew is not installed in a standard prefix on this host")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            bindir = root / "bin"
            log = root / "commands.log"
            self._create_shim(bindir, "uname", 'echo "Darwin"')
            self._create_shim(bindir, "curl", f'printf "curl %s\\n" "$*" >> "{log}"\nexit 99')

            env = dict(os.environ, SETUP_OS="macos", PATH=f"{bindir}:/usr/bin:/bin")
            result = subprocess.run(
                ["bash", "-e", "-o", "pipefail", str(SCRIPT)],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(f"already installed: {existing}", result.stdout)
            self.assertIn(f'eval "$({existing} shellenv)"', result.stdout)
            self.assertFalse(log.exists())

    def test_rejects_non_macos(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            bindir = root / "bin"
            self._create_shim(bindir, "uname", 'echo "Linux"')

            env = dict(os.environ, SETUP_OS="ubuntu", PATH=f"{bindir}:/usr/bin:/bin")
            result = subprocess.run(
                ["bash", "-e", "-o", "pipefail", str(SCRIPT)],
                env=env,
                capture_output=True,
                text=True,
            )
            self.assertEqual(result.returncode, 1)
            self.assertIn("only supports macOS", result.stderr)


if __name__ == "__main__":
    unittest.main()
