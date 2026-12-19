"""Exercise the migrated Linux recipes without package installs or browser access."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from setup_tool import cli
from test_setup import invoke


class OpenCliTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.log = root / "calls"
        (root / "sh").symlink_to("/bin/sh")
        for name in ("npm", "npx", "opencli"):
            command = root / name
            command.write_text('''#!/bin/sh
echo "${0##*/} $*" >> "$CALLS"
case "$1" in
    list) echo '{"dependencies":{}}' ;;
    doctor) exit "${DOCTOR_STATUS:-0}" ;;
esac
''')
            command.chmod(0o755)
        env = patch.dict(os.environ, PATH=str(root), CALLS=str(self.log), DOCTOR_STATUS="0")
        env.start()
        self.addCleanup(env.stop)

    def test_combined_setup_uses_global_skills_and_runs_diagnostics(self):
        with patch.object(cli, "detect_os", return_value="ubuntu"):
            code, _, error = invoke("setup", "opencli", "--apply")
        self.assertEqual(code, 0, error)
        self.assertEqual(self.log.read_text().splitlines(), [
            "npm list --global --depth=0 --json @jackwener/opencli",
            "npm install --global @jackwener/opencli",
            "npx skills add jackwener/opencli --global",
            "opencli doctor",
            "opencli daemon status",
        ])

    def test_check_reports_both_and_preserves_doctor_failure(self):
        with patch.object(cli, "detect_os", return_value="debian"), patch.dict(os.environ, DOCTOR_STATUS="7"):
            code, _, error = invoke("run", "opencli", "--recipe", "check", "--apply")
        self.assertEqual(code, 2)
        self.assertIn("exit code 7", error)
        self.assertEqual(self.log.read_text().splitlines(), ["opencli doctor", "opencli daemon status"])

    def test_linux_installs_preview_without_execution(self):
        for system in ("debian", "ubuntu"):
            for package, command in (("xclip", "sudo apt-get install -y xclip"),
                                     ("opencli", "npm install --global @jackwener/opencli")):
                code, output, error = invoke("install", package, "--os", system)
                self.assertEqual(code, 0, error)
                self.assertIn(command, output)
        self.assertFalse(self.log.exists())
