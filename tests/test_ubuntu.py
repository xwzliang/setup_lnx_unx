"""Exercise Ubuntu installers with fixture commands and no package downloads."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from setup_tool import catalog, recipes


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
        source = source.replace("/usr/local/cuda/bin/nvcc", str(self.root / "nvcc"))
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

    def test_installed_docker_ce_and_compose_are_preserved(self):
        self.stub("dpkg-query", 'echo "install ok installed"')
        self.stub("docker", 'test "$*" = "compose version"')
        for package in ("docker", "docker-compose"):
            result = self.run_recipe(package)
            self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.log.read_text(), "")

    def test_docker_uses_matching_packages_without_removals(self):
        self.stub("docker", "exit 1")
        for status, expected in [("install ok installed", "docker-compose-plugin"),
                                 ("deinstall ok config-files", "docker-compose-v2")]:
            self.stub("dpkg-query", f'echo "{status}"')
            self.log.write_text("")
            result = self.run_recipe("docker-compose")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(self.log.read_text(), f"apt-get install --no-remove -y {expected}\n")
        result = self.run_recipe("docker")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("apt-get install --no-remove -y docker.io", self.log.read_text())

    def test_existing_nvidia_stack_uses_matching_cudnn_without_docker_restart(self):
        self.stub("nvidia-smi", "exit 0")
        self.stub("nvidia-ctk", "exit 0")
        self.stub("sudo", 'echo "$*" >> "$LOG"; if [ "$1" = docker ]; then echo enabled; fi')
        self.stub("apt-cache", "echo '  Candidate: 9.10.0'")
        for major in (12, 13):
            self.log.write_text("")
            self.stub("nvcc", f"echo 'Cuda compilation tools, release {major}.5, V{major}.5'")
            result = self.run_recipe("nvidia")
            self.assertEqual(result.returncode, 0, result.stderr)
            calls = self.log.read_text().splitlines()
            self.assertEqual(calls[0], f"apt-get install -y --no-remove libcudnn9-cuda-{major}")
            self.assertTrue(calls[1].startswith("docker info "))
            self.assertEqual(len(calls), 2)

    def test_failing_driver_stops_before_changing_packages(self):
        self.stub("nvidia-smi", "exit 1")
        result = self.run_recipe("nvidia")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("installed driver", result.stderr)
        self.assertEqual(self.log.read_text(), "")

    def test_nvidia_runtime_configured_when_missing_without_cudnn_source(self):
        self.stub("nvidia-smi", "exit 0")
        self.stub("nvcc", "echo 'release 12.0'")
        self.stub("nvidia-ctk", "exit 0")
        self.stub("apt-cache", "echo '  Candidate: (none)'")
        result = self.run_recipe("nvidia")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Skipping libcudnn9-cuda-12", result.stderr)
        self.assertEqual(self.log.read_text().splitlines()[1:], [
            "nvidia-ctk runtime configure --runtime=docker", "systemctl restart docker",
        ])

    def test_pip_workflows_check_the_cli_environment_before_launch(self):
        for package, action, name in [("llm", "run", "llm-setup"),
                                      ("zotero", "install", "zotero-install")]:
            operation = recipes.select(self.items[package], action, "ubuntu", name)
            with self.subTest(package=package), patch("sys.prefix", "/system"), \
                    patch("sys.base_prefix", "/system"), patch("subprocess.run") as run:
                with self.assertRaisesRegex(catalog.SetupError, "virtual environment"):
                    recipes.preflight(operation, [], {})
                run.assert_not_called()

    def test_bitcoin_uses_stable_tag_and_noble_build_dependencies(self):
        self.stub("git", """if [ "$1" = ls-remote ]; then
            printf '%s\\n' 'hash refs/tags/v32.0rc1' 'hash refs/tags/v31.1' 'hash refs/tags/v31.0'
        else
            echo "$*" >> "$LOG"
        fi""")
        self.stub("cmake", 'echo "cmake $*" >> "$LOG"')
        result = self.run_recipe("bitcoin", HOME=str(self.root))
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = self.log.read_text()
        self.assertIn("--branch v31.1 ", calls)
        self.assertIn("qt6-base-dev", calls)
        self.assertNotIn("libdb4.8", calls)
        self.assertIn(f"-DCMAKE_INSTALL_PREFIX={self.root}/.local", calls)
        self.assertNotIn("add-apt-repository", calls)
