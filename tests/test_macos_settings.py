"""Exercise macOS settings with temporary homes and command shims."""
import os
from pathlib import Path
import plistlib
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "packages/macos-settings/scripts/disable_update_notifications.sh"
CONFIG = SCRIPT.parent / "config"


class FinderSMBTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name)
        self.prefs = self.home / "Library/Preferences/nsmb.conf"
        self.env = dict(os.environ, HOME=str(self.home), SETUP_PYTHON=sys.executable, SETUP_REPO_ROOT=str(self.home),
                        PATH=f"{self.home}:/usr/bin:/bin")

    def shim(self, name, body):
        path = self.home / name
        path.write_text("#!/bin/sh\n" + body + "\n")
        path.chmod(0o755)

    def test_default_setup_creates_private_settings_once(self):
        self.shim("setup", 'echo "$*" >> "$HOME/calls"')
        self.shim("xcode-select", "echo /Library/Developer/CommandLineTools")
        self.shim("sudo", "exit 0")
        command = ["bash", "-e", str(CONFIG / "macos_setup.sh")]
        subprocess.run(command, env=self.env, check=True, capture_output=True)
        self.assertEqual((self.home / "calls").read_text(), "install pyyaml --apply\n")
        data = self.prefs.read_text()
        self.assertEqual(self.prefs.stat().st_mode & 0o777, 0o600)
        self.assertEqual(data.count("file_ids_off="), 3)
        for host in ("imac._smb._tcp.local", "imac.local", "imac"):
            self.assertIn(f"[{host}]\nfile_ids_off=yes\n", data)
        inode = self.prefs.stat().st_ino
        subprocess.run(command, env=self.env, check=True, capture_output=True)
        self.assertEqual(self.prefs.stat().st_ino, inode)
        self.assertEqual(self.prefs.read_text(), data)

    def test_merges_existing_preferences_and_keeps_other_servers_unchanged(self):
        self.prefs.parent.mkdir(parents=True)
        other = b"[default]\r\nfile_ids_off=no\r\n[omv]\r\n# keep\r\nsigning_required=yes\r\n"
        self.prefs.write_bytes(other + b"[imac]\r\nfile_ids_off = no # old\r\n[imac.local]\r\nstreams=yes")
        self.prefs.chmod(0o640)
        for _ in range(2):
            subprocess.run([sys.executable, str(CONFIG / "imac_smb.py")], env=self.env,
                           check=True, capture_output=True)
        self.assertEqual(self.prefs.read_bytes(), other +
                         b"[imac]\r\nfile_ids_off = yes # old\r\n[imac.local]\r\nfile_ids_off=yes\r\n"
                         b"streams=yes\r\n\r\n[imac._smb._tcp.local]\r\nfile_ids_off=yes\r\n")
        self.assertEqual(self.prefs.stat().st_mode & 0o777, 0o640)

    def test_workstation_configures_smb_and_installs_pyyaml_only_on_macos(self):
        self.shim("setup", 'echo "$*"')
        workflow = ROOT / "packages/workstation/scripts/workflows/setup_Ubuntu_Mac.sh"
        for target in ("ubuntu", "macos"):
            env = dict(self.env, SETUP_OS=target)
            result = subprocess.run(["bash", str(workflow)], env=env, text=True, capture_output=True, check=True)
            lines = result.stdout.splitlines()
            calls = [line for line in lines if "macos-settings" in line or "pyyaml" in line]
            expected = ["configure macos-settings --recipe imac-smb --apply", "install pyyaml --apply"]
            self.assertEqual(calls, expected if target == "macos" else [])
            if target == "macos":
                self.assertLess(lines.index("setup python3 --apply"), lines.index("install pyyaml --apply"))


class DisableUpdateNotificationsTests(unittest.TestCase):
    def _create_shims(self, root: Path, *, os_name: str = "Darwin") -> Path:
        bindir = root / "bin"
        bindir.mkdir(exist_ok=True)
        log = root / "commands.log"
        ncprefs_file = root / "ncprefs.plist"

        def write_shim(name: str, body: str) -> None:
            path = bindir / name
            path.write_text(f"#!/bin/sh\n{body}\n")
            path.chmod(0o755)

        write_shim("uname", f'echo "{os_name}"')
        write_shim("killall", f'printf "killall %s\\n" "$*" >> "{log}"')
        write_shim("pkill", f'printf "pkill %s\\n" "$*" >> "{log}"')
        write_shim("launchctl", f'printf "launchctl %s\\n" "$*" >> "{log}"')
        write_shim("softwareupdate", f'printf "softwareupdate %s\\n" "$*" >> "{log}"')
        write_shim("sudo", f'printf "sudo %s\\n" "$*" >> "{log}"\n"$@"')

        defaults = bindir / "defaults"
        defaults.write_text(f'''#!{sys.executable}
import pathlib, plistlib, sys

log = pathlib.Path({str(log)!r})
ncprefs = pathlib.Path({str(ncprefs_file)!r})
with log.open("a") as fh:
    fh.write("defaults " + " ".join(sys.argv[1:]) + "\\n")

cmd = sys.argv[1]
if cmd == "export":
    target = ncprefs if sys.argv[2] == "com.apple.ncprefs" else pathlib.Path(sys.argv[2])
    if target.exists():
        sys.stdout.buffer.write(target.read_bytes())
    else:
        sys.exit(1)
elif cmd == "import":
    target = ncprefs if sys.argv[2] == "com.apple.ncprefs" else pathlib.Path(sys.argv[2])
    data = sys.stdin.buffer.read()
    plistlib.loads(data)
    target.write_bytes(data)
''')
        defaults.chmod(0o755)
        return log

    def test_suppresses_notifications_runs_sudo_by_default_and_prompts_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            home = root / "home"
            prefs = home / "Library/Preferences"
            prefs.mkdir(parents=True)
            sys_prefs = prefs / "com.apple.systempreferences.plist"
            with sys_prefs.open("wb") as fh:
                plistlib.dump({
                    "AttentionPrefBundleIDs": {
                        "com.apple.FollowUpSettings.FollowUpSettingsExtension": 1,
                        "com.apple.unrelated.setting": 1,
                    },
                    "KeepOtherKey": "preserved",
                }, fh)

            ncprefs = root / "ncprefs.plist"
            with ncprefs.open("wb") as fh:
                plistlib.dump({
                    "apps": [
                        {
                            "bundle-id": "_SYSTEM_CENTER_:com.apple.SoftwareUpdateNotification",
                            "auth": 7,
                            "flags": 327688855,
                        },
                        {
                            "bundle-id": "com.example.other",
                            "auth": 7,
                            "flags": 1234,
                        },
                    ]
                }, fh)

            log = self._create_shims(root)
            env = dict(os.environ, HOME=str(home), PATH=f"{root / 'bin'}:/usr/bin:/bin")
            result = subprocess.run(["bash", str(SCRIPT)], env=env, capture_output=True, text=True)

            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("restart your Mac", result.stdout)
            lines = log.read_text().splitlines()
            self.assertIn("defaults write com.apple.SoftwareUpdate UserNotificationDate -date 2099-01-01 00:00:00 +0000", lines)
            self.assertIn("defaults write com.apple.SoftwareUpdate MajorOSUserNotificationDate -date 2099-01-01 00:00:00 +0000", lines)
            self.assertTrue(any(line.startswith("launchctl disable gui/") and line.endswith("/com.apple.SoftwareUpdateNotificationManager") for line in lines))
            self.assertTrue(any(line.startswith("launchctl bootout gui/") and line.endswith("/com.apple.SoftwareUpdateNotificationManager") for line in lines))
            self.assertIn("sudo softwareupdate --schedule off", lines)
            self.assertIn("sudo defaults write /Library/Preferences/com.apple.SoftwareUpdate AutomaticCheckEnabled -bool false", lines)
            self.assertIn("sudo defaults write /Library/Preferences/com.apple.SoftwareUpdate AutomaticDownload -bool false", lines)
            self.assertIn("pkill -KILL -f /SoftwareUpdateNotificationManager.app/Contents/MacOS/SoftwareUpdateNotificationManager", lines)
            self.assertIn("killall usernoted", lines)
            self.assertIn("killall NotificationCenter", lines)
            self.assertIn("killall Dock", lines)

            updated = plistlib.loads(sys_prefs.read_bytes())
            self.assertEqual(updated["AttentionPrefBundleIDs"], {"com.apple.unrelated.setting": 1})
            self.assertEqual(updated["KeepOtherKey"], "preserved")

            updated_nc = plistlib.loads(ncprefs.read_bytes())
            su_entry = updated_nc["apps"][0]
            self.assertEqual(su_entry["auth"], 0)
            self.assertEqual(su_entry["flags"] & 0x0300001F, 0)
            self.assertEqual(updated_nc["apps"][1]["flags"], 1234)

            restore = subprocess.run(["bash", str(SCRIPT), "--restore"], env=env, capture_output=True, text=True)
            self.assertEqual(restore.returncode, 0, restore.stderr)
            self.assertIn("restart your Mac", restore.stdout)
            restored_nc = plistlib.loads(ncprefs.read_bytes())
            self.assertEqual(restored_nc["apps"][0]["auth"], 7)
            self.assertEqual(restored_nc["apps"][0]["flags"] & 0x03000017, 0x03000017)

    def test_custom_defer_until_date(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            home = root / "home"
            home.mkdir()
            log = self._create_shims(root)
            env = dict(os.environ, HOME=str(home), PATH=f"{root / 'bin'}:/usr/bin:/bin")
            result = subprocess.run(
                ["bash", str(SCRIPT), "--defer-until", "2040-01-01 00:00:00 +0000"],
                env=env,
                capture_output=True,
                text=True,
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            lines = log.read_text().splitlines()
            self.assertIn("defaults write com.apple.SoftwareUpdate UserNotificationDate -date 2040-01-01 00:00:00 +0000", lines)
            self.assertIn("defaults write com.apple.SoftwareUpdate MajorOSUserNotificationDate -date 2040-01-01 00:00:00 +0000", lines)

    def test_rejects_non_macos_and_unknown_options(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            self._create_shims(root, os_name="Linux")
            env = dict(os.environ, HOME=str(root), PATH=f"{root / 'bin'}:/usr/bin:/bin")
            non_mac = subprocess.run(["bash", str(SCRIPT)], env=env, capture_output=True, text=True)
            self.assertEqual(non_mac.returncode, 1)
            self.assertIn("only supports macOS", non_mac.stderr)

            self._create_shims(root, os_name="Darwin")
            bad_opt = subprocess.run(["bash", str(SCRIPT), "--with-sudo"], env=env, capture_output=True, text=True)
            self.assertEqual(bad_opt.returncode, 2)
            self.assertIn("Unknown argument", bad_opt.stderr)


if __name__ == "__main__":
    unittest.main()
