"""Recipe integration tests. Only temporary fixture scripts can execute here."""
import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from setup_tool import catalog, cli, managers, python_env, recipes
from test_setup import invoke


class MigratedCatalogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.packages = catalog.load_catalog()

    def test_every_recipe_previews_without_processes(self):
        with patch.object(cli, "load_catalog", return_value=self.packages), patch(
            "subprocess.run", side_effect=AssertionError("preview executed a process")
        ):
            for item in self.packages.values():
                for name, recipe in item.get("recipes", {}).items():
                    for target in recipe["os"]:
                        with self.subTest(package=item["name"], recipe=name, target=target):
                            code, output, error = invoke(recipe["action"], item["name"], "--recipe", name, "--os", target)
                            self.assertEqual(code, 0, error)
                            self.assertIn("Nothing executed", output)

    def test_all_original_files_are_mapped_to_package_owned_files(self):
        mapping = json.loads((catalog.ROOT / "docs/recipe-migration.json").read_text())
        for old, new in mapping.items():
            with self.subTest(old=old):
                destination = catalog.ROOT / new
                self.assertTrue(destination.is_file())
                self.assertFalse(destination.is_symlink())
                self.assertIn(catalog.ROOT / "packages", destination.resolve().parents)
        scripts = {r["script"] for item in self.packages.values() for r in item.get("recipes", {}).values()}
        for old, new in mapping.items():
            if Path(old).suffix in {".sh", ".py"} and not Path(old).name.startswith("test_"):
                self.assertIn(new, scripts)

    def test_recipe_sources_parse_without_running(self):
        for item in self.packages.values():
            for recipe in item.get("recipes", {}).values():
                path = catalog.ROOT / recipe["script"]
                with self.subTest(path=path):
                    if recipe["interpreter"] == "python3":
                        compile(path.read_text(), str(path), "exec")
                    elif recipe["interpreter"] != "node" or shutil.which("node"):
                        flag = "--check" if recipe["interpreter"] == "node" else "-n"
                        result = subprocess.run([recipe["interpreter"], flag, str(path)], capture_output=True, text=True)
                        self.assertEqual(result.returncode, 0, result.stderr)
                    # Bash syntax checking cannot parse embedded Python helpers.
                    text = path.read_text()
                    if "<<'PYCONFIG'" in text:
                        embedded = text.split("<<'PYCONFIG'", 1)[1].split("\n", 1)[1].split("\nPYCONFIG", 1)[0]
                        compile(embedded, str(path) + ":embedded-python", "exec")

    def test_shell_configuration_is_repeatable_in_temporary_home(self):
        with tempfile.TemporaryDirectory(prefix="setup-shell-config-") as directory:
            home = Path(directory)
            # Fixtures satisfy downloads; these tests may only write this home.
            (home / ".oh-my-zsh/custom/plugins/zsh-autosuggestions").mkdir(parents=True)
            (home / ".local/share/setup_lnx_unx").mkdir(parents=True)
            (home / ".local/share/setup_lnx_unx/z.sh").write_text("# fixture\n")
            for shell in ("bash", "zsh"):
                rc = home / f".{shell}rc"
                rc.write_text("# keep personal settings\n")
                recipe = self.packages[shell]["recipes"][shell + "-setup"]
                environment = dict(os.environ, HOME=str(home))
                for _ in range(2):
                    result = subprocess.run(["bash", "-e", str(catalog.ROOT / recipe["script"])],
                                            env=environment, capture_output=True, text=True)
                    self.assertEqual(result.returncode, 0, result.stderr)
                text = rc.read_text()
                self.assertTrue(text.startswith("# keep personal settings\n"))
                self.assertEqual(text.count(f'"$HOME/.{shell}_aliases"'), 2)

    def test_mac_python38_resolves_workstation_pip_requirements_together(self):
        recipe = self.packages["workstation"]["recipes"]["python3-modules-install"]
        self.assertTrue(recipe["requires_venv"])
        source = (catalog.ROOT / recipe["script"]).read_text()
        profile = source.split("<<'PYPROFILE'\n", 1)[1].split("\nPYPROFILE", 1)[0]
        with patch.object(sys, "argv", ["-", str(catalog.ROOT)]), patch.object(sys, "path", sys.path[:]), \
                patch.object(sys, "version_info", (3, 8, 2)), patch.object(catalog, "detect_os", return_value="macos"), \
                patch.object(managers, "require") as require, patch("subprocess.run") as run, \
                contextlib.redirect_stdout(io.StringIO()) as output:
            run.return_value.returncode = 0
            prefix = [python_env.executable(), "-m", "pip", "install"]
            exec(compile(profile, recipe["script"], "exec"), {})
        self.assertIn("Skipping legacy docker-compose", output.getvalue())
        require.assert_called_once_with("pip")
        update, install = [call.args[0] for call in run.call_args_list]
        self.assertEqual(update, [*prefix, "pip>=20.3"])
        self.assertEqual(install[:7], [*prefix, "--upgrade", "--constraint", str(managers.MACOS_PY38_CONSTRAINTS)])
        self.assertIn("trepan3k!=1.5.1", managers.MACOS_PY38_CONSTRAINTS.read_text().splitlines())
        methods = (item.get("install", {}).get("macos", {}) for item in self.packages.values())
        expected = [m["package"] for m in methods if m.get("manager") == "pip" and m["package"] != "docker-compose"]
        self.assertCountEqual(install[7:], expected)
        self.assertIn("python-lsp-server[all]", install)

    @unittest.skipUnless(sys.version_info < (3, 10), "requires an older Python")
    def test_macos_comfyui_rejects_old_python_before_invoking_tools(self):
        recipe = self.packages["comfyui"]["recipes"]["install"]
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run(
                ["/bin/bash", "-e", str(catalog.ROOT / recipe["script"])],
                env=dict(os.environ, HOME=directory, PATH=directory, SETUP_PYTHON=sys.executable),
                text=True, capture_output=True,
            )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("ComfyUI requires Python 3.10", result.stderr)

    def test_macos_comfyui_uses_cli_python_for_pip_and_verification(self):
        recipe = self.packages["comfyui"]["recipes"]["install"]
        self.assertTrue(recipe["requires_venv"])
        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            (home / "git/Downloads/ComfyUI/custom_nodes").mkdir(parents=True)
            tools = home / "bin"
            tools.mkdir()
            for command, body in {
                "git": "exit 0", "xcode-select": "exit 0",
                "python": "exit 27", "pip": "exit 27",
                "venv python": 'if [ "$1" = -c ]; then exit 0; fi\necho "$*"',
            }.items():
                stub = tools / command
                stub.write_text("#!/bin/sh\n" + body + "\n")
                stub.chmod(0o755)
            result = subprocess.run(
                recipes.script_command(recipe, []), cwd=recipes.working_directory(recipe),
                env=dict(os.environ, HOME=directory, PATH=f"{tools}:/usr/bin:/bin",
                         SETUP_PYTHON=str(tools / "venv python")),
                text=True, capture_output=True,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            torch, verify, requirements = result.stdout.splitlines()
            self.assertTrue(torch.startswith("-m pip install --pre torch "))
            self.assertEqual(verify, "verify.py")
            self.assertEqual(requirements, "-m pip install -r requirements.txt")

    def test_combined_zsh_plan_includes_install_and_configure(self):
        with patch("subprocess.run", side_effect=AssertionError("preview ran a process")):
            code, output, error = invoke("setup", "zsh", "--os", "ubuntu")
        self.assertEqual(code, 0, error)
        self.assertLess(output.index("apt-get install"), output.index("Recipe: zsh-setup"))

    def test_keyboard_requires_explicit_variant(self):
        code, _, errors = invoke("configure", "keyboard", "--os", "ubuntu")
        self.assertEqual(code, 2)
        self.assertIn("Choose a configure recipe", errors)

    def test_remove_and_run_cannot_be_selected_implicitly(self):
        for action, package in (("remove", "zotero"), ("run", "workstation")):
            code, _, error = invoke(action, package, "--os", "ubuntu")
            self.assertEqual(code, 2)
            self.assertIn("requires --recipe", error)

    def test_openwrt_recipe_can_be_previewed(self):
        code, output, error = invoke("run", "passwall", "--recipe", "ensure-passwall", "--os", "openwrt")
        self.assertEqual(code, 0, error)
        self.assertIn("sh -e", output)

    def test_infrastructure_recipes_preview_the_native_subcommand(self):
        for action, package, recipe, suffix, arguments in (
            ("run", "immortalwrt", "usb-upgrade-layout", "prepare_upgrade_usb.py layout", ["--disk-bytes", "1024"]),
            ("run", "openwrt", "download-firmware", "install_immortalwrt.py download", ["--firmware", "bios"]),
            ("install", "haos", "provision-vm", "install.mjs provision", ["--vmid", "106"]),
            ("configure", "omv", "configure-vm", "install.py configure", ["--vmid", "107"]),
        ):
            with self.subTest(recipe=recipe):
                code, output, error = invoke(action, package, "--recipe", recipe, "--os", "debian",
                                             "--", *arguments)
                self.assertEqual(code, 0, error)
                self.assertIn(" ".join([suffix, *arguments]), output)
                self.assertIn("Nothing executed", output)

    def test_show_selected_source_and_filtered_json(self):
        code, output, error = invoke("show", "zsh", "--recipe", "zsh-setup", "--source")
        self.assertEqual(code, 0, error)
        self.assertIn("oh-my-zsh", output)
        code, output, _ = invoke("show", "comfyui", "--os", "macos", "--json")
        self.assertEqual(code, 0)
        self.assertTrue(all("macos" in r["os"] for r in json.loads(output)["recipes"].values()))


class RecipeExecutionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="setup-recipes-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        folder = self.root / "packages/demo"
        folder.mkdir(parents=True)
        script = folder / "configure.py"
        script.write_text('''import json, os, pathlib, sys
path = pathlib.Path(os.environ["SETUP_LOG"])
with path.open("a") as file:
    file.write(json.dumps({"phase":"configure", "argv":sys.argv[1:], "cwd":os.getcwd(), "value":os.environ.get("SETUP_VALUE")}) + "\\n")
sys.exit(int(os.environ.get("SETUP_FAIL", "0")))
''')
        self.log = self.root / "events.jsonl"
        self.recipe = {"action": "configure", "os": ["ubuntu"], "script": "packages/demo/configure.py",
                       "interpreter": "python3", "description": "Fixture", "effects": "Writes only temporary test data",
                       "requires": [], "parameters": {
                           "LOG": {"description": "Fixture log", "required": True},
                           "VALUE": {"description": "Literal test input"},
                           "FAIL": {"description": "Fixture status", "default": "0"}}}
        self.item = {"name": "demo", "description": "Fixture", "install": {"ubuntu": {"manager": "apt", "package": "demo"}},
                     "recipes": {"settings": self.recipe}, "defaults": {"configure": {"ubuntu": "settings"}}}
        for mock in (patch.object(cli, "load_catalog", return_value={"demo": self.item}),
                     patch.object(cli, "detect_os", return_value="ubuntu"),
                     patch.object(recipes, "ROOT", self.root),
                     patch.object(recipes, "local_path", lambda path, root=self.root: catalog.local_path(path, root)),
                     patch.object(managers, "require"), patch.object(managers, "install", self.fake_install)):
            mock.start()
            self.addCleanup(mock.stop)

    def fake_install(self, method):
        with self.log.open("a") as file:
            file.write(json.dumps({"phase": "install", "package": method["package"]}) + "\n")

    def events(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []

    def test_combined_apply_order_and_literal_parameter_forwarding(self):
        value = 'spaces; $(touch NEVER) "quotes"'
        code, _, error = invoke("setup", "demo", "--apply", "--set", "LOG=" + str(self.log),
                                "--set", "VALUE=" + value, "--configure-arg=--fixture", "--configure-arg=two words")
        self.assertEqual(code, 0, error)
        self.assertEqual([e["phase"] for e in self.events()], ["install", "configure"])
        event = self.events()[1]
        self.assertEqual(event["value"], value)
        self.assertEqual(event["argv"], ["--fixture", "two words"])
        self.assertEqual(event["cwd"], str(self.root / "packages/demo"))

    def test_missing_required_parameter_blocks_install_too(self):
        code, _, error = invoke("setup", "demo", "--apply")
        self.assertEqual(code, 2)
        self.assertIn("requires --set LOG", error)
        self.assertEqual(self.events(), [])

    def test_wrong_os_never_executes(self):
        with patch.object(cli, "detect_os", return_value="macos"):
            code, _, error = invoke("setup", "demo", "--os", "ubuntu", "--apply", "--set", "LOG=" + str(self.log))
        self.assertEqual(code, 2)
        self.assertIn("refusing", error)
        self.assertEqual(self.events(), [])

    def test_unknown_parameters_and_manager_arguments_are_rejected(self):
        for args in (("configure", "demo", "--set", "HOME=/tmp"),
                     ("install", "demo", "--", "extra-package")):
            self.assertEqual(invoke(*args)[0], 2)
        self.assertEqual(self.events(), [])

    def test_script_status_is_reported(self):
        code, _, error = invoke("configure", "demo", "--apply", "--set", "LOG=" + str(self.log), "--set", "FAIL=23")
        self.assertEqual(code, 2)
        self.assertIn("exit code 23", error)

    def test_failed_install_stops_before_configuration(self):
        with patch.object(managers, "install", side_effect=catalog.SetupError("fixture installation failed")):
            code, _, error = invoke("setup", "demo", "--apply", "--set", "LOG=" + str(self.log))
        self.assertEqual(code, 2)
        self.assertIn("fixture installation failed", error)
        self.assertEqual(self.events(), [])

    def test_positional_arguments_are_not_interpreted_by_a_shell(self):
        argument = '; touch ' + str(self.root / "SHOULD_NOT_EXIST")
        code, _, error = invoke("configure", "demo", "--apply", "--set", "LOG=" + str(self.log), "--", argument)
        self.assertEqual(code, 0, error)
        self.assertEqual(self.events()[0]["argv"], [argument])
        self.assertFalse((self.root / "SHOULD_NOT_EXIST").exists())

    def test_recipe_paths_and_default_action_are_validated(self):
        recipes.validate_recipes(self.item, self.root)
        self.item["defaults"]["install"] = {"ubuntu": "settings"}
        with self.assertRaises(ValueError):
            recipes.validate_recipes(self.item, self.root)
        self.item["defaults"].pop("install")
        self.recipe["script"] = "/etc/passwd"
        with self.assertRaises(catalog.SetupError):
            recipes.validate_recipes(self.item, self.root)

    def test_existing_workflow_uses_caller_directory_and_fixed_arguments(self):
        workflow = self.root / "setup_demo"
        workflow.mkdir()
        (self.root / self.recipe["script"]).rename(workflow / "configure.py")
        self.recipe["script"] = "setup_demo/configure.py"
        self.recipe["arguments"] = {"minimum": 1, "usage": "FILE", "prefix": ["configure"]}
        recipes.validate_recipes(self.item, self.root)
        code, _, error = invoke("configure", "demo", "--apply", "--set", "LOG=" + str(self.log),
                                "--", "relative file")
        self.assertEqual(code, 0, error)
        event, = self.events()
        self.assertEqual(event["argv"], ["configure", "relative file"])
        self.assertEqual(event["cwd"], os.getcwd())

    def test_recipe_cannot_borrow_another_package_workflow(self):
        workflow = self.root / "setup_other"
        workflow.mkdir()
        (workflow / "configure.py").touch()
        self.recipe["script"] = "setup_other/configure.py"
        with self.assertRaisesRegex(ValueError, "must belong"):
            recipes.validate_recipes(self.item, self.root)

    def test_configure_commands_can_be_provided_by_install_phase(self):
        self.recipe["requires"] = ["package-provided-command"]
        initial = recipes.shutil.which
        def available(command):
            if command == "package-provided-command":
                return "/fixture/command" if self.events() else None
            return initial(command)
        with patch.object(recipes.shutil, "which", side_effect=available):
            code, _, error = invoke("setup", "demo", "--apply", "--set", "LOG=" + str(self.log))
        self.assertEqual(code, 0, error)

    def test_reserved_parameters_are_rejected(self):
        self.recipe["parameters"]["REPO_ROOT"] = {"description": "bad override"}
        with self.assertRaisesRegex(ValueError, "reserved"):
            recipes.validate_recipes(self.item, self.root)


if __name__ == "__main__":
    unittest.main()
