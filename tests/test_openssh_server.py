"""Exercise macOS openssh-server setup and Remote Login recipe with shims."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from test_setup import invoke

SCRIPT = Path(__file__).resolve().parents[1] / "packages/openssh-server/scripts/macos/enable_remote_login.sh"


class OpenSSHServerMacOSTests(unittest.TestCase):
    def _create_shims(
        self,
        root: Path,
        *,
        os_name: str = "Darwin",
        launchctl_enabled: bool = False,
        initial_on: bool = False,
        set_output: str = "",
        set_exit: int = 0,
        enable_on_set: bool = True,
    ):
        bindir = root / "bin"
        bindir.mkdir(exist_ok=True)
        log = root / "commands.log"
        state = root / "remote_login_on"
        if initial_on:
            state.write_text("on\n")

        def write_shim(name: str, body: str) -> None:
            path = bindir / name
            path.write_text(f"#!/bin/sh\n{body}\n")
            path.chmod(0o755)

        write_shim("uname", f'echo "{os_name}"')
        write_shim("sudo", f'printf "sudo %s\\n" "$*" >> "{log}"\nexec "$@"')

        if launchctl_enabled:
            write_shim(
                "launchctl",
                f'''printf "launchctl %s\\n" "$*" >> "{log}"
case "$1" in
    print-disabled)
        printf '\\t\\t"com.openssh.sshd" => enabled\\n'
        exit 0
        ;;
    print)
        exit 0
        ;;
esac
exit 1''',
            )
        else:
            write_shim(
                "launchctl",
                f'''printf "launchctl %s\\n" "$*" >> "{log}"
case "$1" in
    print-disabled)
        printf '\\t\\t"com.openssh.sshd" => disabled\\n'
        exit 0
        ;;
    print)
        exit 113
        ;;
esac
exit 1''',
            )

        enable_line = f'echo on > "{state}"' if enable_on_set else ":"
        escaped_output = set_output.replace("'", "'\"'\"'")
        write_shim(
            "systemsetup",
            f'''printf "systemsetup %s\\n" "$*" >> "{log}"
case "$1" in
    -getremotelogin)
        if [ -f "{state}" ]; then
            echo "Remote Login: On"
        else
            echo "Remote Login: Off"
        fi
        exit 0
        ;;
    -setremotelogin)
        if [ "$2" = "on" ]; then
            {enable_line}
            [ -n '{escaped_output}' ] && printf '%s\\n' '{escaped_output}'
            exit {set_exit}
        fi
        ;;
esac
exit 1''',
        )
        return log

    def test_setup_preview_orders_brew_install_before_remote_login(self):
        with patch("subprocess.run", side_effect=AssertionError("preview ran a process")):
            code, output, error = invoke("setup", "openssh-server", "--os", "macos")
        self.assertEqual(code, 0, error)
        self.assertIn("Nothing executed", output)
        self.assertLess(output.index("brew install openssh"), output.index("Recipe: enable-remote-login"))

    def test_noop_without_sudo_when_launchctl_already_enabled(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            log = self._create_shims(root, launchctl_enabled=True, initial_on=True)
            env = dict(os.environ, SETUP_OS="macos", PATH=f"{root / 'bin'}:/usr/bin:/bin")
            result = subprocess.run(["bash", "-e", "-o", "pipefail", str(SCRIPT)],
                                    env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("already enabled", result.stdout)
            lines = log.read_text().splitlines()
            self.assertFalse(any(line.startswith("sudo ") for line in lines))

    def test_enables_remote_login_via_systemsetup(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            log = self._create_shims(root, launchctl_enabled=False, initial_on=False, enable_on_set=True)
            env = dict(os.environ, SETUP_OS="macos", PATH=f"{root / 'bin'}:/usr/bin:/bin")
            result = subprocess.run(["bash", "-e", "-o", "pipefail", str(SCRIPT)],
                                    env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Remote Login (built-in sshd) is enabled", result.stdout)
            lines = log.read_text().splitlines()
            self.assertIn("sudo systemsetup -setremotelogin on", lines)

    def test_reports_full_disk_access_error_even_when_systemsetup_exits_zero(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self._create_shims(
                root,
                launchctl_enabled=False,
                initial_on=False,
                set_output="setremotelogin: Turning Remote Login on or off requires Full Disk Access privileges.",
                set_exit=0,
                enable_on_set=False,
            )
            env = dict(os.environ, SETUP_OS="macos", PATH=f"{root / 'bin'}:/usr/bin:/bin")
            result = subprocess.run(["bash", "-e", "-o", "pipefail", str(SCRIPT)],
                                    env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 1)
            self.assertIn("Full Disk Access", result.stderr)
            self.assertIn("System Settings > General > Sharing > Remote Login", result.stderr)

    def test_reports_generic_failure_when_systemsetup_fails(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self._create_shims(
                root,
                launchctl_enabled=False,
                initial_on=False,
                set_output="setremotelogin: error",
                set_exit=1,
                enable_on_set=False,
            )
            env = dict(os.environ, SETUP_OS="macos", PATH=f"{root / 'bin'}:/usr/bin:/bin")
            result = subprocess.run(["bash", "-e", "-o", "pipefail", str(SCRIPT)],
                                    env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 1)
            self.assertIn("exit code 1", result.stderr)

    def test_rejects_non_macos(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self._create_shims(root, os_name="Linux")
            env = dict(os.environ, SETUP_OS="ubuntu", PATH=f"{root / 'bin'}:/usr/bin:/bin")
            result = subprocess.run(["bash", "-e", "-o", "pipefail", str(SCRIPT)],
                                    env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 1)
            self.assertIn("only supports macOS", result.stderr)


if __name__ == "__main__":
    unittest.main()
