"""Exercise managed and active pip environments without downloading packages."""
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import call, patch

from setup_tool import catalog, cli, managers, python_env
from test_setup import invoke


class PythonEnvironmentTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="setup home ")
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        for mock in (patch.object(Path, "home", return_value=self.home),
                     patch.object(sys, "prefix", sys.base_prefix),
                     patch.object(cli, "detect_os", return_value="macos")):
            mock.start()
            self.addCleanup(mock.stop)
        self.root = python_env.directory()
        self.python = str(self.root / "bin/python3")

    def test_previews_wrong_host_and_missing_prerequisites_never_create(self):
        with patch("subprocess.run", side_effect=AssertionError("preview executed a command")):
            for args in (("install", "numpy"), ("install", "pyyaml"),
                         ("run", "workstation", "--recipe", "python3-modules-install")):
                code, preview, error = invoke(*args)
                self.assertEqual(code, 0, error)
                self.assertIn(str(self.root), preview)
            self.assertEqual(invoke("install", "numpy", "--os", "ubuntu", "--apply")[0], 2)
            with patch("shutil.which", return_value=None):
                self.assertEqual(invoke("install", "comfyui", "--apply")[0], 2)
        self.assertFalse(self.root.parent.exists())

    def test_native_install_creates_once_and_reuses_for_script_and_pip(self):
        calls = []

        def run(argv, **kwargs):
            calls.append((argv, kwargs.get("env")))
            if argv[1:3] == ["-m", "venv"]:
                (self.root / "pyvenv.cfg").touch()
            status = 1 if argv[1:4] == ["-m", "pip", "show"] else 0
            return subprocess.CompletedProcess(argv, status, "", "")

        with patch("subprocess.run", side_effect=run), patch.object(managers, "macos_python38", return_value=False):
            for args in (("install", "numpy"), ("install", "black"),
                         ("run", "workstation", "--recipe", "python3-modules-install"),
                         ("run", "comfyui", "--recipe", "verify")):
                code, _, error = invoke(*args, "--apply")
                self.assertEqual(code, 0, error)
        self.assertEqual([a for a, _ in calls if a[1:3] == ["-m", "venv"]],
                         [[sys.executable, "-m", "venv", str(self.root)]])
        pip = [a for a, _ in calls if a[1:3] == ["-m", "pip"]]
        self.assertEqual(pip, [[self.python, "-m", "pip", action, name]
                               for name in ("numpy", "black") for action in ("show", "install")])
        scripts = [(a, env) for a, env in calls if env and "SETUP_PYTHON" in env]
        self.assertEqual(len(scripts), 2)
        self.assertEqual(scripts[1][0][0], self.python)
        for _, env in scripts:
            self.assertEqual(env["SETUP_PYTHON"], self.python)
            self.assertEqual(env["SETUP_CLI_PYTHON"], sys.executable)
            self.assertEqual(env["VIRTUAL_ENV"], str(self.root))
            self.assertEqual(env["PATH"].split(os.pathsep)[0], str(self.root / "bin"))

    def test_pyyaml_uses_isolated_pip_and_checks_the_original_python(self):
        target = str(self.home / "Library/Python/site-packages")
        missing = subprocess.CompletedProcess([], 1)
        site = subprocess.CompletedProcess([], 0, target + "\n")
        ok = subprocess.CompletedProcess([], 0)
        with patch.dict(os.environ, SETUP_CLI_PYTHON="/cli/python3"), \
             patch.object(sys, "executable", self.python), \
             patch("subprocess.run", side_effect=[missing, site, ok, ok]) as run:
            runpy.run_path(str(catalog.ROOT / "packages/pyyaml/scripts/install.py"), run_name="__main__")
        probe, query, install, verify = run.call_args_list
        self.assertEqual(probe.args[0][:2], ["/cli/python3", "-c"])
        self.assertIn("from yaml", probe.args[0][2])
        self.assertEqual(query.args[0], ["/cli/python3", "-m", "site", "--user-site"])
        self.assertEqual(install, call([self.python, "-m", "pip", "install", "--target", target, "PyYAML"], check=True))
        self.assertEqual(verify, call(probe.args[0], check=True))

    def test_pyyaml_does_not_fall_back_to_system_pip_when_user_site_is_disabled(self):
        disabled = subprocess.CompletedProcess([], 1, "/disabled\n")
        with patch.dict(os.environ, SETUP_CLI_PYTHON="/cli/python3"), \
             patch("subprocess.run", return_value=disabled) as run, \
             self.assertRaisesRegex(SystemExit, "user site is unavailable"):
            runpy.run_path(str(catalog.ROOT / "packages/pyyaml/scripts/install.py"), run_name="__main__")
        self.assertEqual(run.call_count, 2)

    def test_pyyaml_respects_active_environment_and_skips_existing_import(self):
        ok = subprocess.CompletedProcess([], 0)
        missing = subprocess.CompletedProcess([], 1)
        with patch.dict(os.environ, SETUP_CLI_PYTHON=sys.executable), \
             patch("subprocess.run", side_effect=[missing, ok, ok, ok]) as run:
            for _ in range(2):
                runpy.run_path(str(catalog.ROOT / "packages/pyyaml/scripts/install.py"), run_name="__main__")
        self.assertEqual(run.call_count, 4)
        self.assertEqual(run.call_args_list[1], call([sys.executable, "-m", "pip", "install", "PyYAML"], check=True))
        self.assertEqual(run.call_args_list[-1], run.call_args_list[0])

    def test_active_interpreter_wins(self):
        active = self.home / "project/.venv"
        python = str(active / "bin/python")
        with patch.object(sys, "prefix", str(active)), patch.object(sys, "executable", python), \
                patch("subprocess.run", return_value=subprocess.CompletedProcess([], 0)) as run:
            python_env.prepare()
            self.assertEqual(python_env.executable(), python)
            self.assertEqual(python_env.environment()["VIRTUAL_ENV"], str(active))
            self.assertEqual(run.call_args.args[0][0], python)
            run.assert_called_once()
        self.assertFalse(self.root.parent.exists())

    def test_existing_directory_and_symlink_are_preserved(self):
        self.root.mkdir(parents=True)
        marker = self.root / "personal"
        marker.write_text("keep")
        with patch("subprocess.run", side_effect=AssertionError("unexpected command")):
            with self.assertRaises(catalog.SetupError):
                python_env.prepare()
            self.root.rename(self.home / "original")
            self.root.symlink_to(self.home / "original")
            with self.assertRaises(catalog.SetupError):
                python_env.prepare()
        self.assertEqual(marker.read_text(), "keep")

    def test_failed_creation_can_be_retried_without_using_system_pip(self):
        with patch("subprocess.run", side_effect=subprocess.CalledProcessError(1, "venv")) as run:
            code, _, error = invoke("install", "numpy", "--apply")
            self.assertEqual(code, 2)
            self.assertIn("ensurepip", error)
            run.assert_called_once()
        self.assertFalse(self.root.exists())

    def test_broken_environment_blocks_pip_and_recipes(self):
        self.root.mkdir(parents=True)
        (self.root / "pyvenv.cfg").touch()
        failed = subprocess.CompletedProcess([], 1, "", "wrong virtual environment or Python version")
        with patch("subprocess.run", return_value=failed) as run:
            for args in (("install", "numpy"), ("run", "workstation", "--recipe", "python3-modules-install")):
                code, _, error = invoke(*args, "--apply")
                self.assertEqual(code, 2)
                self.assertIn("wrong virtual environment", error)
            self.assertEqual([call.args[0][:2] for call in run.call_args_list], [[self.python, "-I"]] * 2)
        self.assertTrue((self.root / "pyvenv.cfg").exists())
