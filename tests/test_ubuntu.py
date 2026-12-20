"""Exercise Ubuntu installers with fixture commands and no package downloads."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from setup_tool import catalog


class UbuntuRecipes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.items = catalog.load_catalog()

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.log = self.root / "commands"
        self.log.touch()
        self.stub("sudo", 'echo "$*" >> "$LOG"; if [ "$1" = tee ]; then cat >> "$LOG"; fi')
        self.stub("curl", 'echo "$*" >> "$LOG"; echo fixture')
        self.stub("gpg", "cat")
        self.stub("dpkg", "echo amd64")
        self.stub("wget", 'echo "$*" >> "$LOG"')

    def stub(self, name, body):
        path = self.root / name
        path.write_text("#!/bin/sh\n" + body + "\n")
        path.chmod(0o755)

    def run_recipe(self, package, recipe=None, **env):
        item = self.items[package]
        recipe = recipe or item["defaults"]["install"]["ubuntu"]
        script = catalog.ROOT / item["recipes"][recipe]["script"]
        release = self.root / "os-release"
        release.write_text("VERSION_ID=24.04\nVERSION_CODENAME=noble\n")
        source = script.read_text().replace("/etc/os-release", str(release))
        source = source.replace("/etc/apt/", str(self.root / "apt") + "/")
        return subprocess.run(
            ["bash", "-eo", "pipefail", "-c", source], cwd=self.root,
            env=dict(os.environ, PATH=f"{self.root}:/usr/bin:/bin", LOG=str(self.log), **env),
            text=True, capture_output=True,
        )

    def test_ubuntu_package_sources(self):
        self.assertEqual(self.items["slock"]["install"]["ubuntu"]["package"], "suckless-tools")
        self.assertNotIn("ubuntu", self.items["go-dep"]["install"])
        self.assertEqual(self.items["zshdb"]["install"]["ubuntu"]["manager"], "brew")
        for package, recipe, expected in [
            ("emacs", "emacs-apt-install", "emacs-gtk"),
            ("latex", "latex-chinese-xelatex-install", "fonts-wqy-zenhei"),
            ("azure-functions-core-tools", None, "azure-functions-core-tools-4"),
        ]:
            with self.subTest(package=package):
                self.log.write_text("")
                result = self.run_recipe(package, recipe)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(expected, self.log.read_text())
        self.assertIn("/ubuntu/24.04/", self.log.read_text())

    def test_vagrant_adds_release_source_only_without_a_candidate(self):
        for candidate in ("(none)", "2.4.0"):
            with self.subTest(candidate=candidate):
                self.log.write_text("")
                self.stub("apt-cache", f"echo '  Candidate: {candidate}'")
                result = self.run_recipe("vagrant")
                self.assertEqual(result.returncode, 0, result.stderr)
                calls = self.log.read_text()
                self.assertEqual("https://apt.releases.hashicorp.com noble main" in calls,
                                 candidate == "(none)")
                self.assertTrue(calls.endswith("apt-get install --no-remove -y vagrant\n"))
