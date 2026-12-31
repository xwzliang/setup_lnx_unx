"""Exercise the OMV LaunchAgent without loading a service or contacting a NAS."""

import importlib.util
from pathlib import Path
import plistlib
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1] / "packages/samba/scripts/macos"
SPEC = importlib.util.spec_from_file_location("omv_agent", SCRIPTS / "omv_agent.py")
AGENT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(AGENT)


class OMVReconnectTests(unittest.TestCase):
    def test_install_and_remove_only_manage_the_agent(self):
        def compile_helper(command, check):
            self.assertIn(str(SCRIPTS / "omv.m"), command)
            Path(command[-1]).write_bytes(b"fixture")

        with tempfile.TemporaryDirectory() as tmp, patch.object(
            Path, "home", return_value=Path(tmp)
        ), patch.object(AGENT.os, "getuid", return_value=501), patch.object(
            AGENT, "launchctl", return_value=True
        ) as ctl, patch.object(AGENT.subprocess, "run", side_effect=compile_helper):
            AGENT.configure()
            plist = Path(tmp) / "Library/LaunchAgents" / f"{AGENT.LABEL}.plist"
            job = plistlib.loads(plist.read_bytes())
            self.assertTrue(job["RunAtLoad"])
            self.assertEqual(job["StartInterval"], 60)
            helper, = job["ProgramArguments"]
            self.assertEqual(Path(helper).read_bytes(), b"fixture")
            ctl.assert_called_with("bootstrap", "gui/501", str(plist))
            log = Path(job["StandardErrorPath"])
            log.touch()
            AGENT.configure(remove=True)
            ctl.assert_called_with("bootout", f"gui/501/{AGENT.LABEL}")
            self.assertFalse(plist.exists())
            self.assertFalse(Path(helper).exists())
            self.assertTrue(log.exists())

    @unittest.skipUnless(sys.platform == "darwin", "requires the macOS NetFS SDK")
    def test_native_mount_table_checks(self):
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / "test"
            subprocess.run([
                "/usr/bin/clang", "-Wall", "-Werror", "-fobjc-arc", "-framework",
                "Foundation", "-framework", "NetFS", "-I", str(SCRIPTS),
                str(Path(__file__).with_suffix(".m")), "-o", str(binary),
            ], check=True)
            subprocess.run([str(binary)], check=True, timeout=10)
