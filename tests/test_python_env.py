"""Exercise managed and active pip environments without downloading packages."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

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
            for args in (("install", "numpy"), ("run", "workstation", "--recipe", "python3-modules-install")):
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
            self.assertEqual(env["VIRTUAL_ENV"], str(self.root))
            self.assertEqual(env["PATH"].split(os.pathsep)[0], str(self.root / "bin"))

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
